"use strict";
// Uses the workspace's locked web3.js and SPL Token dependencies. Devnet only.
const fs = require("node:fs");
const path = require("node:path");
const crypto = require("node:crypto");
const { Connection, Keypair, PublicKey, SystemProgram, Transaction, TransactionInstruction, sendAndConfirmTransaction, LAMPORTS_PER_SOL } = require("@solana/web3.js");
const { TOKEN_PROGRAM_ID, createMint, getMint, getAccount, getOrCreateAssociatedTokenAccount, getAssociatedTokenAddressSync, mintToChecked } = require("@solana/spl-token");
const GENESIS = "EtWTRABZaYq6iMfeYKouRu166VU2xqa1wcaWoxPkrZBG";
const OLD_PROGRAM = "DDNC5iENR2hGuqYUWdng2Yru94YugtJLf37QEqutVH4J";
const RPC = "https://api.devnet.solana.com";
const LOADER = new PublicKey("BPFLoaderUpgradeab1e11111111111111111111111");
const state = process.env.ECHOLOOM_FALLBACK_STATE;
const check = (ok, message) => { if (!ok) throw new Error(message); };
const digest = s => crypto.createHash("sha256").update(s).digest();
const equal = (a,b) => a.equals(b);
const key = role => Keypair.fromSecretKey(Uint8Array.from(JSON.parse(fs.readFileSync(path.join(state,"keys",role+".json"),"utf8"))));
const file = name => path.join(state,name);
const write = (name, contents) => {
  const dest = file(name);
  const tmp = dest + ".tmp-" + crypto.randomUUID();
  fs.writeFileSync(tmp, contents, {mode:0o600,flag:"wx"});
  fs.renameSync(tmp,dest);
};
const options = {commitment:"confirmed",preflightCommitment:"confirmed"};
async function main() {
  check(state && process.env.ECHOLOOM_FALLBACK_RPC === RPC, "Use the Devnet-only wrapper");
  const program = key("program").publicKey, admin = key("admin"), pause = key("pause").publicKey,
    mintKey = key("mint"), mint = mintKey.publicKey, treasury = key("treasury").publicKey,
    signer = new PublicKey(process.env.ECHOLOOM_FALLBACK_SIGNER),
    buyer = new PublicKey(process.env.ECHOLOOM_FALLBACK_BUYER);
  const roles = [program,admin.publicKey,pause,mint,treasury,signer,buyer];
  check(roles.every(p=>!equal(p,PublicKey.default) && PublicKey.isOnCurve(p.toBytes())) &&
    new Set(roles.map(String)).size===roles.length && String(program)!==OLD_PROGRAM, "Invalid or duplicate deployment identity");
  const config = PublicKey.findProgramAddressSync([Buffer.from("marketplace_config")],program)[0];
  const domain = digest("echoloom-independent-devnet-v1:"+program.toBase58());
  const treasuryAta = getAssociatedTokenAddressSync(mint,treasury);
  const buyerAta = getAssociatedTokenAddressSync(mint,buyer);
  const identity = {program:String(program),admin:String(admin.publicKey),pause:String(pause),mint:String(mint),
    treasury:String(treasury),signer:String(signer),buyer:String(buyer),config:String(config),
    domain:domain.toString("hex"),treasury_ata:String(treasuryAta),buyer_ata:String(buyerAta)};
  if(fs.existsSync(file("identity.json"))) {
    check(JSON.stringify(JSON.parse(fs.readFileSync(file("identity.json"),"utf8")))===JSON.stringify(identity),
      "Stored deployment identity differs; use the original buyer and signer");
  } else write("identity.json",JSON.stringify(identity,null,2)+"\n");
  const command=process.argv[2];
  if(command==="identity") { console.log(JSON.stringify(identity,null,2)); return; }
  const conn=new Connection(RPC,"confirmed");
  check(await conn.getGenesisHash()===GENESIS,"RPC is not Solana Devnet");
  const binary=fs.readFileSync("target/deploy/echoloom_marketplace.so");
  async function deployed() {
    const info=await conn.getAccountInfo(program);
    if(!info) return false;
    check(info.executable && equal(info.owner,LOADER) && info.data.length===36 && info.data.readUInt32LE(0)===2,
      "New program address already has an unexpected account");
    const dataAddress=PublicKey.findProgramAddressSync([program.toBuffer()],LOADER)[0];
    check(info.data.subarray(4,36).equals(dataAddress.toBuffer()),"Invalid program data address");
    const data=await conn.getAccountInfo(dataAddress);
    check(data && equal(data.owner,LOADER) && !data.executable && data.data.length>=45+binary.length &&
      data.data.readUInt32LE(0)===3 && data.data[12]===1 &&
      data.data.subarray(13,45).equals(admin.publicKey.toBuffer()),"Unexpected program upgrade authority or layout");
    check(data.data.subarray(45,45+binary.length).equals(binary),"Deployed bytes differ from prepared artifact; do not upgrade automatically");
    return true;
  }
  async function checkConfig() {
    const info=await conn.getAccountInfo(config);
    if(!info) return false;
    check(equal(info.owner,program) && !info.executable && info.data.length===239, "Unexpected config account");
    const raw=info.data;
    check(raw.subarray(0,8).equals(digest("account:MarketplaceConfig").subarray(0,8)) && raw[8]===1 &&
      [admin.publicKey,pause,signer,mint,TOKEN_PROGRAM_ID,treasury].every((p,i)=>raw.subarray(10+i*32,42+i*32).equals(p.toBuffer())) &&
      raw.subarray(202,234).equals(domain) && raw.readUInt32LE(234)>=1 && raw[238]===0, "Config differs from prepared identities or is paused");
    return true;
  }
  async function checkMint() {
    const info=await conn.getAccountInfo(mint);
    if(!info) return false;
    const value=await getMint(conn,mint,"confirmed",TOKEN_PROGRAM_ID);
    check(value.isInitialized && value.decimals===6 && value.mintAuthority?.equals(admin.publicKey) && value.freezeAuthority===null,
      "Unexpected mint authority, decimals or freeze authority");
    return true;
  }
  if(command==="deployed") { console.log(await deployed()?"yes":"no"); return; }
  if(command==="prepare" || command==="deploy") {
    const exists=await deployed();
    const balance=await conn.getBalance(admin.publicKey);
    // Conservative allowance for program data capacity + upload buffer + fees.
    const rent=exists?0:(await conn.getMinimumBalanceForRentExemption(2*binary.length+45))+
      (await conn.getMinimumBalanceForRentExemption(binary.length+37))+
      (await conn.getMinimumBalanceForRentExemption(36));
    const budget=rent+Math.ceil(0.1*LAMPORTS_PER_SOL);
    console.log(JSON.stringify({network:"devnet",...identity,program_deployed:exists,binary_bytes:binary.length,
      admin_sol:balance/LAMPORTS_PER_SOL,conservative_budget_sol:budget/LAMPORTS_PER_SOL,
      buyer_sol:(await conn.getBalance(buyer))/LAMPORTS_PER_SOL,ready_to_deploy:balance>=budget},null,2));
    if(command==="deploy") check(balance>=budget,"Fund the printed admin public key with Devnet SOL first");
    return;
  }
  check(await deployed(),"Program is not deployed");
  if(command==="initialize") {
    if(!(await checkMint())) await createMint(conn,admin,admin.publicKey,null,6,mintKey,options,TOKEN_PROGRAM_ID);
    check(await checkMint(),"Mint initialization not confirmed");
    if(!(await checkConfig())) {
      const ix=new TransactionInstruction({programId:program,keys:[
        {pubkey:admin.publicKey,isSigner:true,isWritable:true},
        {pubkey:config,isSigner:false,isWritable:true},
        {pubkey:mint,isSigner:false,isWritable:false},
        {pubkey:TOKEN_PROGRAM_ID,isSigner:false,isWritable:false},
        {pubkey:SystemProgram.programId,isSigner:false,isWritable:false},
      ],data:Buffer.concat([digest("global:initialize_marketplace").subarray(0,8),treasury.toBuffer(),signer.toBuffer(),pause.toBuffer(),domain])});
      console.log("Initialize signature:",await sendAndConfirmTransaction(conn,new Transaction().add(ix),[admin],options));
    }
    check(await checkConfig(),"Config initialization not confirmed");
    await getOrCreateAssociatedTokenAccount(conn,admin,mint,treasury,false,"confirmed",options,TOKEN_PROGRAM_ID);
    const buyerAccount=await getOrCreateAssociatedTokenAccount(conn,admin,mint,buyer,false,"confirmed",options,TOKEN_PROGRAM_ID);
    // Mint once, and refuse an ambiguous retry if balance was moved after a lost response.
    // A pre-broadcast intent remains until the actual mint/balance is checked.
    const funded=file("funded.json"), intent=file("funding-intent.json"), target=100_000_000n;
    if(!fs.existsSync(funded)) {
      if(fs.existsSync(intent)) {
        check(buyerAccount.amount===target,"Funding attempt already recorded; inspect Devnet mint history before retrying");
      } else {
        check(buyerAccount.amount===0n,"Buyer already funded outside this script; inspect before minting");
        write("funding-intent.json",JSON.stringify({buyer:String(buyer),amount:String(target)})+"\n");
        const sig=await mintToChecked(conn,admin,mint,buyerAta,admin,target,6,[],options,TOKEN_PROGRAM_ID);
        console.log("Buyer funding signature:",sig);
      }
      check((await getAccount(conn,buyerAta,"confirmed",TOKEN_PROGRAM_ID)).amount===target,"Buyer funding not confirmed");
      write("funded.json",JSON.stringify({buyer:String(buyer),amount:String(target)})+"\n");
    }
    return;
  }
  check(command==="verify","Unknown command");
  check(await checkMint() && await checkConfig(),"Mint or config is missing");
  const t=await getAccount(conn,treasuryAta,"confirmed",TOKEN_PROGRAM_ID), b=await getAccount(conn,buyerAta,"confirmed",TOKEN_PROGRAM_ID);
  check(t.owner.equals(treasury) && t.mint.equals(mint) && b.owner.equals(buyer) && b.mint.equals(mint),"Unexpected token account");
  const backend={SOLANA_PAYMENTS_ENABLED:"false",SOLANA_CREATOR_SELF_SERVICE_ENABLED:"true",SOLANA_RPC_URL:RPC,
    SOLANA_PROGRAM_ID:String(program),SOLANA_CONFIG_PDA:String(config),SOLANA_MINT:String(mint),SOLANA_PLATFORM_WALLET:String(treasury),
    SOLANA_DEPLOYMENT_DOMAIN_HASH:domain.toString("hex"),SOLANA_EXPECTED_SIGNER_PUBKEY:String(signer)};
  const frontend={NEXT_PUBLIC_SOLANA_CLUSTER:"devnet",NEXT_PUBLIC_SOLANA_RPC_URL:RPC,NEXT_PUBLIC_ECHOOLOOM_PROGRAM_ID:String(program),
    NEXT_PUBLIC_ECHOOLOOM_CONFIG_PDA:String(config),NEXT_PUBLIC_ECHOOLOOM_TOKEN_MINT:String(mint),NEXT_PUBLIC_ECHOOLOOM_TOKEN_DECIMALS:"6",
    NEXT_PUBLIC_ECHOOLOOM_TOKEN_PROGRAM_ID:String(TOKEN_PROGRAM_ID),NEXT_PUBLIC_ECHOOLOOM_TREASURY_WALLET:String(treasury),
    NEXT_PUBLIC_ECHOOLOOM_TREASURY_ATA:String(treasuryAta),NEXT_PUBLIC_ECHOOLOOM_PAYMENT_SIGNER:String(signer),
    NEXT_PUBLIC_ECHOOLOOM_DOMAIN_HASH:domain.toString("hex")};
  for(const [name,values] of [["backend.env.fragment",backend],["frontend.env.fragment",frontend]])
    write(name,Object.entries(values).map(([k,v])=>k+"="+v).join("\n")+"\n");
  write("deployment.json",JSON.stringify({network:"devnet",...identity,backend,frontend,buyer_token_minor_units:String(b.amount),
    buyer_sol:(await conn.getBalance(buyer))/LAMPORTS_PER_SOL},null,2)+"\n");
  console.log(JSON.stringify({verified:true,...identity,buyer_token_minor_units:String(b.amount),
    buyer_sol:(await conn.getBalance(buyer))/LAMPORTS_PER_SOL,files:state},null,2));
}
main().catch(e=>{console.error("Independent Devnet failed:",e.message);process.exitCode=1;});
