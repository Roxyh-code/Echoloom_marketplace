import { test, expect } from "@playwright/test";
import { generateKeyPairSync, sign } from "node:crypto";
import { PublicKey } from "@solana/web3.js";
import { readCurrentSegment } from "./rehearsal-reader";

const backend = "http://127.0.0.1:8001";
test("explicit wallet change blocks stale restore and verifies a newly selected account", async ({ page }) => {
  expect((await page.request.post(backend + "/__test/reset")).ok()).toBeTruthy();
  const keys = [0, 1].map(() => generateKeyPairSync("ed25519"));
  const addresses = keys.map(k => new PublicKey(k.publicKey.export({type:"spki",format:"der"}).subarray(-32)).toBase58());
  await page.exposeFunction("signCheckoutTest", (index: number, message: number[]) =>
    Array.from(sign(null, Buffer.from(message), keys[index].privateKey)));
  await page.addInitScript(({addresses}) => {
    const accounts = addresses.map(address => ({address, chains:["solana:devnet"]}));
    let current = 0;
    let connected = true;
    const listeners = new Set<() => void>();
    const bridge = window as unknown as {
      signCheckoutTest: (index:number, message:number[]) => Promise<number[]>;
      checkoutTestSelect: (index:number) => void;
    };
    bridge.checkoutTestSelect = index => {
      current = index;
      for (const listener of listeners) listener();
    };
    const wallet = {
      name:"Checkout test wallet", version:"1.0.0",
      icon:"data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg'/%3E",
      chains:["solana:devnet"],
      get accounts(){ return connected ? [accounts[current]] : []; },
      features:{
        "standard:connect":{version:"1.0.0",connect:async()=>{connected=true; return {accounts:[accounts[current]]};}},
        "standard:events":{version:"1.0.0",on:(_event:string, listener:()=>void)=>{listeners.add(listener);return()=>{listeners.delete(listener);};}},
        "solana:signMessage":{version:"1.0.0",signMessage:async({message}:{message:Uint8Array})=>[{signature:Uint8Array.from(await bridge.signCheckoutTest(current,Array.from(message))),signedMessage:message}]},
        "solana:signAndSendTransaction":{version:"1.0.0",signAndSendTransaction:async()=>{throw Error("No real transactions in this test");}},
      },
    };
    type Registry = { register: (wallet: unknown) => void };
    window.addEventListener("wallet-standard:app-ready", event=>(event as CustomEvent<Registry>).detail.register(wallet));
    window.dispatchEvent(new CustomEvent("wallet-standard:register-wallet",{detail:(api:Registry)=>api.register(wallet)}));
  },{addresses});
  expect((await page.request.post(backend+"/api/account/register",{data:{username:"switchwallet",password:"test-password-12345"}})).ok()).toBeTruthy();
  const ids: string[] = [];
  for(const name of ["Rin","Tao"]){
    const created=await page.request.post(backend+"/api/rehearsal/characters",{data:{operation_id:crypto.randomUUID(),name,description:name+" remembers the station."}});
    expect(created.status()).toBe(201);
    ids.push((await created.json()).character_id);
  }
  expect((await page.request.post(backend+"/__test/long-story/true")).ok()).toBeTruthy();
  const created=await page.request.post(backend+"/api/rehearsal/scenes",{data:{operation_id:crypto.randomUUID(),character_ids:ids,setup:{premise:"Two travelers meet in a winter storm."}}});
  expect(created.status()).toBe(201);
  const sid=(await created.json()).id;
  // Bind the original wallet using the real server challenge, not a mock.
  const challenge=await page.request.post(backend+"/api/payments/wallet/challenge",{data:{wallet:addresses[0]}});
  expect(challenge.ok()).toBeTruthy();
  const {challenge_id,message}=await challenge.json();
  expect((await page.request.post(backend+"/api/payments/wallet/verify",{data:{challenge_id,signature_b64:sign(null,Buffer.from(message),keys[0].privateKey).toString("base64")}})).ok()).toBeTruthy();
  await page.goto("/rehearsal?view=setup&scene="+sid);
  await page.getByRole("button",{name:/Start rehearsal/}).click();
  await readCurrentSegment(page);
  await page.getByRole("button",{name:"Unlock story"}).click();
  const sheet=page.getByRole("dialog");
  const short=(a:string)=>a.slice(0,6)+"…"+a.slice(-4);
  await expect(sheet.getByText("Verified wallet: "+short(addresses[0]))).toBeVisible();
  await sheet.getByRole("button",{name:"Change wallet"}).click();
  await expect(sheet.getByRole("button",{name:"Connect wallet",exact:true})).toBeEnabled();
  await expect(sheet.getByText(/previous wallet remains bound/)).toBeVisible();
  // A wallet event while switching must not silently restore the old account.
  await page.evaluate(()=> (window as unknown as {checkoutTestSelect:(i:number)=>void}).checkoutTestSelect(0));
  await sheet.getByRole("button",{name:"Connect wallet",exact:true}).click();
  await expect(sheet.getByRole("alert")).toContainText("Select a different account");
  expect(await (await page.request.get(backend+"/api/payments/wallet")).json()).toEqual({wallet:addresses[0],verified:true});
  await sheet.getByRole("button",{name:"Cancel wallet change"}).click();
  await expect(sheet.getByText("Verified wallet: "+short(addresses[0]))).toBeVisible();
  await sheet.getByRole("button",{name:"Change wallet"}).click();
  await page.evaluate(()=> (window as unknown as {checkoutTestSelect:(i:number)=>void}).checkoutTestSelect(1));
  await expect(sheet.getByRole("button",{name:"Connect wallet",exact:true})).toBeEnabled();
  await sheet.getByRole("button",{name:"Connect wallet",exact:true}).click();
  await expect(sheet.getByText("Verified wallet: "+short(addresses[1]))).toBeVisible();
  expect(await (await page.request.get(backend+"/api/payments/wallet")).json()).toEqual({wallet:addresses[1],verified:true});
  await expect(sheet.getByRole("button",{name:"Get payment quote"})).toBeDisabled();
  // Reopening normally restores the newly verified wallet, not the old binding.
  await sheet.getByRole("button",{name:"Return to story"}).click();
  await page.getByRole("button",{name:"Unlock story"}).click();
  await expect(sheet.getByText("Verified wallet: "+short(addresses[1]))).toBeVisible();
});
