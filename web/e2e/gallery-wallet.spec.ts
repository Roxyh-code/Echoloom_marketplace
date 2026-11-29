import { test, expect, type Page } from "@playwright/test";
import { generateKeyPairSync, sign } from "node:crypto";
import { PublicKey, Transaction } from "@solana/web3.js";
import { galleryAccount, galleryCapture, galleryPortrait, galleryShot } from "./gallery-capture";
import { readCurrentSegment } from "./rehearsal-reader";

const backend = "http://127.0.0.1:8001";

// Actual Ed25519 proof over the server's challenge using an ephemeral test key.
// The browser wallet is a Wallet Standard fixture, not Phantom and never a funding source.
function testWallet() {
  const { publicKey, privateKey } = generateKeyPairSync("ed25519");
  const address = new PublicKey(publicKey.export({ type: "spki", format: "der" }).subarray(-32)).toBase58();
  return { address, sign: (message: number[]) => Array.from(sign(null, Buffer.from(message), privateKey)) };
}

async function installWallet(page: Page, wallet: ReturnType<typeof testWallet>, send?: (wire: number[]) => Promise<number[]>) {
  if (send) await page.exposeFunction("gallerySendTransaction", send);
  await page.exposeFunction("gallerySignMessage", wallet.sign);
  await page.addInitScript(({ address }) => {
    const account = { address, chains: ["solana:devnet"] };
    let accounts: typeof account[] = [];
    const wallet = {
      version: "1.0.0",
      name: "Demo Wallet (test)",
      icon: "data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'%3E%3Crect width='32' height='32' rx='8' fill='%237b5bcc'/%3E%3C/svg%3E",
      chains: ["solana:devnet"],
      get accounts() { return accounts; },
      features: {
        "standard:connect": { version: "1.0.0", connect: async (options?: { silent?: boolean }) => {
          if (!options?.silent) accounts = [account];
          return { accounts };
        }},
        "standard:events": { version: "1.0.0", on: () => () => {} },
        "solana:signMessage": { version: "1.0.0", signMessage: async ({ message }: { message: Uint8Array }) => {
          const bridge = window as unknown as { gallerySignMessage: (bytes: number[]) => Promise<number[]> };
          return [{ signature: Uint8Array.from(await bridge.gallerySignMessage(Array.from(message))), signedMessage: message }];
        }},
        "solana:signAndSendTransaction": { version: "1.0.0", signAndSendTransaction: async ({ transaction }: { transaction: Uint8Array }) => {
          const bridge = window as unknown as { gallerySendTransaction?: (wire: number[]) => Promise<number[]> };
          if (bridge.gallerySendTransaction) return [{signature:Uint8Array.from(await bridge.gallerySendTransaction(Array.from(transaction)))}];
          throw new Error("Gallery fixture cannot send transactions");
        }},
      },
    };
    type Registry = { register: (wallet: unknown) => void };
    window.addEventListener("wallet-standard:app-ready", event => (event as CustomEvent<Registry>).detail.register(wallet));
    window.dispatchEvent(new CustomEvent("wallet-standard:register-wallet", { detail: (api: Registry) => api.register(wallet) }));
  }, { address: wallet.address });
}

async function createCharacter(page: Page, name: string) {
  const response = await page.request.post(backend + "/api/rehearsal/characters", {
    data: { operation_id: crypto.randomUUID(), name, description: name + " is a traveler with a forgotten promise." },
  });
  expect(response.status()).toBe(201);
  const id: string = (await response.json()).character_id;
  await galleryPortrait(page, id);
  return id;
}

test.describe("Product gallery: wallet and creator economy", () => {
  test.skip(!galleryCapture, "Isolated gallery capture only");
  test.beforeEach(async ({ page }) => {
    expect((await page.request.post(backend + "/__test/reset")).ok()).toBeTruthy();
    await page.setViewportSize({ width: 390, height: 844 });
  });

  test("creator signs payout challenge, enables earnings and sees persisted listing", async ({ page }) => {
    await galleryAccount(page, "gallery_creator");
    const id = await createCharacter(page, "Hazel");
    const wallet = testWallet();
    await installWallet(page, wallet);
    await page.goto("/characters/publish?character=" + id);
    await expect(page.getByRole("heading", { name: "Publish a character" })).toBeVisible();
    await expect(page.getByAltText("Portrait of Hazel")).toBeVisible();
    await galleryShot(page, "publish-form");
    await page.getByRole("link", { name: /Set up earnings/ }).click();
    await expect(page.getByLabel("Payout wallet")).toHaveValue("Demo Wallet (test)");
    await page.getByRole("checkbox").check();
    await expect(page.getByRole("button", { name: "Connect and verify wallet" })).toBeEnabled();
    await galleryShot(page, "creator-wallet-connect");
    await page.getByRole("button", { name: "Connect and verify wallet" }).click();
    await expect(page.getByRole("heading", { name: "Payout wallet verified" })).toBeVisible();
    await expect(page.getByText(wallet.address, { exact: true })).toBeVisible();
    await galleryShot(page, "creator-wallet-verified");
    await page.getByRole("link", { name: /Continue to publishing/ }).click();
    const optIn = page.getByRole("checkbox", { name: /Enable earnings for this character/ });
    await expect(optIn).toBeVisible();
    await optIn.check();
    await page.getByRole("checkbox", { name: /I confirm I have the rights/ }).check();
    await optIn.scrollIntoViewIfNeeded();
    await galleryShot(page, "monetization-opt-in");
    await page.getByRole("button", { name: "Publish to Marketplace" }).click();
    await expect(page.getByText("Published.", { exact: true })).toBeVisible();
    await page.getByText("Published.", { exact: true }).scrollIntoViewIfNeeded();
    await galleryShot(page, "monetization-published");
    await page.goto("/characters/earnings");
    await expect(page.getByText("Monetization enabled", { exact: true })).toBeVisible();
    const earnings = await (await page.request.get(backend + "/api/payments/creator/earnings")).json();
    expect(earnings.payout_wallet).toBe(wallet.address);
    expect(earnings.listings).toEqual(expect.arrayContaining([expect.objectContaining({ character_id: id, status: "enabled" })]));
    expect(earnings.paid_unlocks).toBe(0);
    expect(earnings.recent_transactions).toHaveLength(0);
    await galleryShot(page, "creator-earnings-enabled");
  });

  test("buyer reaches the story allowance and verifies a separate wallet", async ({ page }) => {
    // Two independent monetized creators, then a third account as the buyer.
    for (const name of ["Rin", "Tao"]) {
      await galleryAccount(page, "gallery_" + name.toLowerCase());
      const id = await createCharacter(page, name);
      const recipient = testWallet();
      const challenge = await page.request.post(backend + "/api/payments/creator/wallet/challenge", {
        data: { wallet: recipient.address },
      });
      expect(challenge.ok()).toBeTruthy();
      const { challenge_id, message } = await challenge.json();
      const proof = await page.request.post(backend + "/api/payments/creator/wallet/verify", {
        data: { challenge_id, signature_b64: Buffer.from(recipient.sign(Array.from(Buffer.from(message, "utf8")))).toString("base64") },
      });
      expect(proof.ok()).toBeTruthy();
      expect((await proof.json()).ready).toBe(true);
      const listing = await page.request.post(backend + "/api/marketplace/listings", {
        data: { character_id: id, name, short_description: name + " is a traveler with a forgotten promise.",
          tags: ["Mystery"], public_personality: ["Determined"], rights_basis: "original",
          rights_confirmed: true, enable_earnings: true },
      });
      expect(listing.ok()).toBeTruthy();
      expect((await listing.json()).monetization_enabled).toBe(true);
      expect((await page.request.post(backend + "/api/account/logout")).ok()).toBeTruthy();
    }
    await galleryAccount(page, "gallery_reader");
    const wallet = testWallet();
    let approve!: () => void;
    const approved = new Promise<void>(resolve => { approve = resolve; });
    let transactionSeen = false;
    await installWallet(page, wallet, async wire => {
      const tx = Transaction.from(Buffer.from(wire));
      expect(tx.feePayer?.toBase58()).toBe(wallet.address);
      expect(tx.instructions).toHaveLength(2);
      transactionSeen = true;
      await approved;
      // Sign locally with the ephemeral buyer. Never broadcast or contact a chain.
      return wallet.sign(Array.from(tx.serializeMessage()));
    });
    await page.request.post(backend + "/__test/long-story/true");
    await page.goto("/marketplace");
    for (const name of ["Rin", "Tao"]) {
      await page.getByRole("button", { name: "Select " + name + " for your cast" }).click();
    }
    await page.getByRole("button", { name: /Set the scene/ }).click();
    await expect(page).toHaveURL(/\/rehearsal\?view=setup&scene=/);
    const sid = new URL(page.url()).searchParams.get("scene")!;
    await page.getByLabel("What situation are they in?", { exact: false })
      .fill("Two travelers meet at the station during a winter storm.");
    await page.getByRole("button", { name: /Start rehearsal/ }).click();
    await readCurrentSegment(page);
    await expect(page.getByRole("status", { name: "Story access" })).toContainText("Story allowance reached");
    await page.getByRole("button", { name: "Unlock story" }).click();
    const sheet = page.getByRole("dialog");
    await expect(sheet.getByRole("button", { name: "Connect wallet" })).toBeEnabled();
    await galleryShot(page, "buyer-wallet-connect");
    await sheet.getByRole("button", { name: "Connect wallet" }).click();
    await expect(sheet.getByText(/Verified wallet:/)).toBeVisible();
    expect(await (await page.request.get(backend + "/api/payments/wallet")).json()).toEqual({ wallet: wallet.address, verified: true });
    await expect(sheet.getByRole("button", { name: "Get payment quote" })).toBeDisabled();
    await galleryShot(page, "buyer-wallet-verified");

    // Demonstrate only the implemented quote-review UI. The real server stays
    // payment-disabled. This UI fixture is NOT a valid signed quote or chain proof.
    await page.route("**/api/payments/readiness/*", route => route.fulfill({ json: { available: true, reason: "gallery UI fixture" } }));
    await page.route("**/api/payments/quote", route => {
      expect(route.request().postDataJSON()).toEqual({ scene_id: sid, buyer_wallet: wallet.address });
      return route.fulfill({ json: {
        order_id: crypto.randomUUID(), expires_at: new Date(Date.now() + 15 * 60 * 1000).toISOString(),
        amount_minor_units: 1000000, decimals: 6, payout_lines: [],
        program_id: "", mint: "", config_pda: "", receipt_pda: "",
        signer_pubkey: "", authorization_message_b64: "", authorization_signature_b64: "",
      } });
    });
    // Reopen the sheet to fetch the fixture readiness for the verified wallet.
    await sheet.getByRole("button", { name: "Return to story" }).click();
    await page.getByRole("button", { name: "Unlock story" }).click();
    await expect(sheet.getByRole("button", { name: "Get payment quote" })).toBeEnabled();
    await sheet.getByRole("button", { name: "Get payment quote" }).click();
    await expect(sheet.getByText(/Quoted amount: 1/)).toBeVisible();
    await expect(sheet.getByRole("button", { name: "Confirm payment" })).toBeEnabled();
    await galleryShot(page, "buyer-quote-preview");
    // Do not click Confirm payment; no transaction or entitlement is fabricated.
    const access = await (await page.request.get(backend + "/api/rehearsal/scenes/" + sid + "/access")).json();
    expect(access.payment_required).toBe(true);

    // Separate, explicitly synthetic settlement scenario: real signed server quote,
    // real transaction builder, synthetic RPC and a persisted test-only ledger.
    await sheet.getByRole("button", { name: "Return to story" }).click();
    await page.unroute("**/api/payments/readiness/*");
    await page.unroute("**/api/payments/quote");
    expect((await page.request.post(backend + "/__test/gallery-payment")).ok()).toBeTruthy();
    await page.route(/^https:\/\/api\.devnet\.solana\.com\/?$/, async route => {
      const headers = {"access-control-allow-origin":"*", "access-control-allow-headers":"*", "access-control-allow-methods":"POST, OPTIONS"};
      if (route.request().method() === "OPTIONS") return route.fulfill({status:204,headers});
      const request = route.request().postDataJSON();
      let result: unknown;
      if (request.method === "getGenesisHash") result = "EtWTRABZaYq6iMfeYKouRu166VU2xqa1wcaWoxPkrZBG";
      else if (request.method === "getMultipleAccounts") result = {context:{slot:42}, value:request.params[0].map(() => ({data:["","base64"],owner:"TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA",executable:false,lamports:2039280,rentEpoch:0}))};
      else if (request.method === "getLatestBlockhash") result = {context:{slot:42},value:{blockhash:"11111111111111111111111111111111",lastValidBlockHeight:200}};
      else throw Error("Unexpected gallery RPC method: "+request.method);
      return route.fulfill({headers,json:{jsonrpc:"2.0",id:request.id,result}});
    });
    await page.getByRole("button", { name: "Unlock story" }).click();
    await expect(sheet.getByRole("button", { name: "Get payment quote" })).toBeEnabled();
    const quoteResponse = page.waitForResponse(r => r.url().endsWith("/api/payments/quote") && r.request().method() === "POST");
    await sheet.getByRole("button", { name: "Get payment quote" }).click();
    const signedQuote = await (await quoteResponse).json();
    expect(signedQuote.payout_lines.map((p:{amount_minor_units:number}) => p.amount_minor_units).sort((a:number,b:number)=>a-b)).toEqual([100000,450000,450000]);
    await expect(sheet.getByRole("button",{name:"Confirm payment"})).toBeEnabled();
    await galleryShot(page,"buyer-signed-quote");
    await sheet.getByRole("button",{name:"Confirm payment"}).click();
    await expect.poll(()=>transactionSeen).toBe(true);
    await expect(sheet.getByText("Open your wallet to review and approve the transaction.")).toBeVisible();
    await galleryShot(page,"buyer-approve-payment");
    approve();
    await expect(page.getByRole("status",{name:"Story access"})).toContainText("40 / 80 sentences");
    await expect(sheet).not.toBeVisible();
    const unlocked = await (await page.request.get(backend+"/api/rehearsal/scenes/"+sid+"/access")).json();
    expect(unlocked).toMatchObject({free_sentence_limit:80,generated_sentences:40,payment_required:false});
    await galleryShot(page,"buyer-story-unlocked");
    for (const name of ["rin","tao"]) {
      expect((await page.request.post(backend+"/api/account/logout")).ok()).toBeTruthy();
      expect((await page.request.post(backend+"/api/account/login",{data:{username:"gallery_"+name,password:"gallery-fixture-password-2026"}})).ok()).toBeTruthy();
      await page.goto("/characters/earnings");
      await expect(page.getByText("1 paid story unlock",{exact:true})).toBeVisible();
      const paid = await (await page.request.get(backend+"/api/payments/creator/earnings")).json();
      expect(paid.paid_unlocks).toBe(1);
      expect(paid.totals).toEqual([{mint:signedQuote.mint,amount_minor_units:450000}]);
      expect(paid.recent_transactions).toHaveLength(1);
      await galleryShot(page,"creator-paid-"+name);
    }
  });
});
