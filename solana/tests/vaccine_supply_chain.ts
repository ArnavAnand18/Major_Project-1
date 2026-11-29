import * as anchor from "@coral-xyz/anchor";
import { expect } from "chai";
import { createHash } from "crypto";

describe("vaccine_supply_chain", () => {
  const provider = anchor.AnchorProvider.env(); anchor.setProvider(provider);
  // Anchor attaches the generated account/method namespaces dynamically to
  // `workspace`; the local test runner supplies this concrete program at runtime.
  const program: any = anchor.workspace.VaccineSupplyChain;
  const admin = provider.wallet.publicKey;
  const manufacturer = anchor.web3.Keypair.generate();
  const distributor = anchor.web3.Keypair.generate();
  const centre = anchor.web3.Keypair.generate();
  const outsider = anchor.web3.Keypair.generate();
  const reviewers = Array.from({ length: 5 }, () => anchor.web3.Keypair.generate());
  const council = anchor.web3.PublicKey.findProgramAddressSync([Buffer.from("verifier_council")], program.programId)[0];
  const authority = anchor.web3.PublicKey.findProgramAddressSync([Buffer.from("authority_config")], program.programId)[0];
  const openVialPolicy = anchor.web3.PublicKey.findProgramAddressSync([Buffer.from("open_vial_policy")], program.programId)[0];
  const role = (actor: anchor.web3.PublicKey) => anchor.web3.PublicKey.findProgramAddressSync([Buffer.from("role_assignment"), actor.toBuffer()], program.programId)[0];
  const digest = (id: string) => createHash("sha256").update(id).digest();
  const batchId = `PENTA-INDEX-${Date.now()}`; const batchDigest = digest(batchId);
  const batch = anchor.web3.PublicKey.findProgramAddressSync([Buffer.from("vaccine_batch"), batchDigest], program.programId)[0];
  const inventory = (batchKey: anchor.web3.PublicKey, facility: anchor.web3.PublicKey) => anchor.web3.PublicKey.findProgramAddressSync([Buffer.from("inventory"), batchKey.toBuffer(), facility.toBuffer()], program.programId)[0];
  const checkpointDigest = (batchKey: anchor.web3.PublicKey, actor: anchor.web3.PublicKey, temperatureTenths: number, facilityCode: string) => {
    const capturedAt = new anchor.BN(1_792_800_000);
    const data = Buffer.concat([
      batchKey.toBuffer(), actor.toBuffer(), Buffer.from([1]), Buffer.from([facilityCode.length, 0, 0, 0]), Buffer.from(facilityCode),
      capturedAt.toArrayLike(Buffer, "le", 8), Buffer.from([1]), Buffer.from([temperatureTenths, 0]), Buffer.from([1, 0]),
    ]);
    return { capturedAt, digest: createHash("sha256").update(data).digest() };
  };

  const waitForLocalConfirmation = async (signature: string) => {
    for (let attempt = 0; attempt < 80; attempt += 1) {
      const status = (await provider.connection.getSignatureStatuses([signature])).value[0];
      if (status?.err) throw new Error(`Local transaction failed: ${JSON.stringify(status.err)}`);
      if (status?.confirmationStatus === "confirmed" || status?.confirmationStatus === "finalized") return;
      await new Promise((resolve) => setTimeout(resolve, 250));
    }
    throw new Error(`Local transaction was not confirmed within 20 seconds: ${signature}`);
  };

  before(async () => {
    for (const wallet of [manufacturer, distributor, centre, outsider, ...reviewers]) {
      const signature = await provider.connection.requestAirdrop(wallet.publicKey, 2 * anchor.web3.LAMPORTS_PER_SOL);
      await waitForLocalConfirmation(signature);
    }
    try {
      const existingAuthority: any = await program.account.authorityConfig.fetch(authority);
      expect(existingAuthority.administrator.toBase58()).eq(admin.toBase58());
    } catch {
      await program.methods.initializeAuthority().accounts({ administrator: admin, authorityConfig: authority }).rpc();
    }
    await program.methods.initializeVerifierCouncil(reviewers.map((reviewer) => reviewer.publicKey))
      .accounts({ administrator: admin, authorityConfig: authority, council }).rpc();
    try {
      await program.account.roleAssignment.fetch(role(admin));
    } catch {
      await program.methods.grantRole(admin, { administrator: {} }).accounts({ administrator: admin, authorityConfig: authority, roleAssignment: role(admin) }).rpc();
    }
    await program.methods.grantRole(manufacturer.publicKey, { manufacturer: {} }).accounts({ administrator: admin, authorityConfig: authority, roleAssignment: role(manufacturer.publicKey) }).rpc();
    await program.methods.grantRole(distributor.publicKey, { distributor: {} }).accounts({ administrator: admin, authorityConfig: authority, roleAssignment: role(distributor.publicKey) }).rpc();
    await program.methods.grantRole(outsider.publicKey, { distributor: {} }).accounts({
      administrator: admin, authorityConfig: authority, roleAssignment: role(outsider.publicKey)
    }).rpc();
    await program.methods.grantRole(centre.publicKey, { vaccinationCentre: {} }).accounts({ administrator: admin, authorityConfig: authority, roleAssignment: role(centre.publicKey) }).rpc();
    try {
      await program.account.openVialPolicy.fetch(openVialPolicy);
      await program.methods.setOpenVialPolicy(new anchor.BN(3_600)).accounts({ administrator: admin, authorityConfig: authority, openVialPolicy }).rpc();
    } catch {
      await program.methods.initializeOpenVialPolicy(new anchor.BN(3_600)).accounts({ administrator: admin, authorityConfig: authority, openVialPolicy }).rpc();
    }
  });

  const pda = (label: string, ...seeds: Buffer[]) =>
    anchor.web3.PublicKey.findProgramAddressSync([Buffer.from(label), ...seeds], program.programId)[0];
  const hold = pda("manufacturer_hold", manufacturer.publicKey.toBuffer());
  const shipmentFor = (batchKey: anchor.web3.PublicKey) => pda("shipment", batchKey.toBuffer());
  const distributorInventory = (batchKey: anchor.web3.PublicKey) => inventory(batchKey, distributor.publicKey);
  const shipmentAccounts = (batchKey: anchor.web3.PublicKey) => ({
    batch: batchKey, shipment: shipmentFor(batchKey), manufacturerHold: hold,
    destinationInventory: distributorInventory(batchKey)
  });
  const dispatch = (batchKey: anchor.web3.PublicKey, quantity: number) =>
    program.methods.dispatchShipment(new anchor.BN(quantity), [...digest("Dispatch sheet")]).accounts({
      manufacturer: manufacturer.publicKey, manufacturerRole: role(manufacturer.publicKey), batch: batchKey,
      sourceInventory: inventory(batchKey, manufacturer.publicKey), distributor: distributor.publicKey,
      distributorRole: role(distributor.publicKey), shipment: shipmentFor(batchKey)
    }).signers([manufacturer]).rpc();
  const receipt = (batchKey: anchor.web3.PublicKey, counted: number, reportsMatch = true, signer = distributor) =>
    program.methods.recordShipmentReceipt(new anchor.BN(counted), [...digest("Count worksheet")], reportsMatch)
      .accounts({
        ...shipmentAccounts(batchKey), distributor: signer.publicKey, distributorRole: role(signer.publicKey),
        destinationInventory: inventory(batchKey, signer.publicKey)
      })
      .signers([signer]).rpc();
  const shipmentVote = (batchKey: anchor.web3.PublicKey, reviewer: anchor.web3.Keypair, approve: boolean) =>
    program.methods.voteShipmentDispute(approve)
      .accounts({ verifier: reviewer.publicKey, council, ...shipmentAccounts(batchKey) }).signers([reviewer]).rpc();

  async function expectRejection(operation: Promise<unknown>, expected: string) {
    let reason: unknown;
    try { await operation; } catch (error) { reason = error; }
    expect(String(reason)).to.contain(expected);
  }

  function batchClaim(id: string) {
    const idHash = digest(id);
    const evidenceHash = digest("Independent verification sample evidence");
    const batchKey = pda("vaccine_batch", idHash);
    const review = pda("batch_review", manufacturer.publicKey.toBuffer(), idHash, evidenceHash);
    const claim = { batchId: id, batchIdDigest: [...idHash], productCode: "PENTAVALENT",
      manufactureDay: 20000, expiryDay: 40000, initialQuantity: new anchor.BN(500), documentHash: [...evidenceHash] };
    const submit = () => program.methods.submitBatchReview(claim).accounts({
      manufacturer: manufacturer.publicKey, roleAssignment: role(manufacturer.publicKey), council, review, manufacturerHold: hold
    }).signers([manufacturer]).rpc();
    const register = (quantity = 500) => program.methods.registerBatch({ ...claim, initialQuantity: new anchor.BN(quantity) })
      .accounts({ manufacturer: manufacturer.publicKey, roleAssignment: role(manufacturer.publicKey), review, manufacturerHold: hold,
        batch: batchKey, manufacturerInventory: inventory(batchKey, manufacturer.publicKey) }).signers([manufacturer]).rpc();
    const vote = (reviewer: anchor.web3.Keypair) => program.methods.voteBatchReview(true, 0)
      .accounts({ verifier: reviewer.publicKey, council, review }).signers([reviewer]).rpc();
    return { batchKey, review, submit, register, vote };
  }

  async function approveBatch(id: string, activate: boolean) {
    const prepared = batchClaim(id);
    await prepared.submit();
    for (const reviewer of reviewers.slice(0, 3)) await prepared.vote(reviewer);
    if (activate) await prepared.register();
    return prepared;
  }

  it("registers inventory, transfers/consumes quantity, records vial opening/checkpoint evidence, and recalls an authorised batch", async () => {
    const manufacturerInventory = inventory(batch, manufacturer.publicKey);
    const centreInventory = inventory(batch, centre.publicKey);
    const { register, review, submit, vote } = batchClaim(batchId);
    await submit();
    await expectRejection(vote(outsider), "InvalidVerifier");
    await vote(reviewers[0]);
    await expectRejection(vote(reviewers[0]), "DuplicateVerificationVote");
    await vote(reviewers[1]);
    await expectRejection(register(500), "BatchApprovalRequired");
    expect(await program.account.inventory.fetchNullable(manufacturerInventory)).eq(null);
    await vote(reviewers[2]);
    await expectRejection(register(450), "VerificationClaimMismatch");
    const registrationSignature = await register(500);
    expect((await program.account.batchReview.fetch(review)).activated).eq(true);
    const transferFromManufacturer = program.methods.transferCustody().accounts({
      batch, currentCustodian: manufacturer.publicKey, currentRole: role(manufacturer.publicKey),
      nextRole: role(distributor.publicKey), nextCustodian: distributor.publicKey
    }).signers([manufacturer]);
    const quantityFrom = (sender: anchor.web3.Keypair, sourceInventory: anchor.web3.PublicKey) =>
      program.methods.transferQuantity(new anchor.BN(150)).accounts({
        sourceFacility: sender.publicKey, sourceRole: role(sender.publicKey), batch, sourceInventory,
        destinationRole: role(centre.publicKey), destinationFacility: centre.publicKey, payer: sender.publicKey,
        destinationInventory: centreInventory
      }).signers([sender]).rpc();
    await expectRejection(transferFromManufacturer.rpc(), "ShipmentRequired");
    await expectRejection(quantityFrom(manufacturer, manufacturerInventory), "ShipmentRequired");
    await expectRejection(dispatch(batch, 499), "ShipmentQuantityChanged");
    const dispatchSignature = await dispatch(batch, 500);
    expect((await program.account.inventory.fetch(manufacturerInventory)).availableQuantity.toNumber()).eq(0);
    expect(await program.account.inventory.fetchNullable(distributorInventory(batch))).eq(null);
    expect((await program.account.batch.fetch(batch)).currentCustodian.equals(manufacturer.publicKey)).eq(true);
    await expectRejection(transferFromManufacturer.rpc(), "ShipmentLocked");
    await expectRejection(receipt(batch, 500, true, outsider), "ShipmentWrongDistributor");
    const receiptSignature = await receipt(batch, 500);
    expect((await program.account.shipment.fetch(shipmentFor(batch))).status).deep.eq({ matched: {} });
    expect((await program.account.manufacturerHold.fetch(hold)).openCases).eq(0);
    await expectRejection(receipt(batch, 500), "ShipmentStateMismatch");
    const quantityTransferSignature = await quantityFrom(distributor, distributorInventory(batch));
    const openingNonce = createHash("sha256").update(`${batch.toBase58()}:${centre.publicKey.toBase58()}:${Date.now()}`).digest();
    const vialOpening = anchor.web3.PublicKey.findProgramAddressSync([Buffer.from("vial_opening"), batch.toBuffer(), centre.publicKey.toBuffer(), openingNonce], program.programId)[0];
    const vialOpeningSignature = await program.methods.recordVialOpening([...openingNonce]).accounts({ centre: centre.publicKey, centreRole: role(centre.publicKey), batch, centreInventory, openVialPolicy, payer: centre.publicKey, vialOpening }).signers([centre]).rpc();
    const consumptionSignature = await program.methods.consumeDoses(new anchor.BN(10)).accounts({ centre: centre.publicKey, centreRole: role(centre.publicKey), batch, centreInventory, vialOpening }).signers([centre]).rpc();
    const temperature = checkpointDigest(batch, distributor.publicKey, 89, "NCR-DIST-A");
    const checkpoint = anchor.web3.PublicKey.findProgramAddressSync([Buffer.from("temperature_checkpoint"), temperature.digest], program.programId)[0];
    const checkpointSignature = await program.methods.recordTemperatureCheckpoint([...temperature.digest], { distributorReceipt: {} }, "NCR-DIST-A", temperature.capturedAt, 89, { outOfRange: {} }, null).accounts({ batch, currentCustodian: distributor.publicKey, currentRole: role(distributor.publicKey), payer: distributor.publicKey, checkpoint }).signers([distributor]).rpc();
    const recallSignature = await program.methods.setRecall().accounts({ batch, actor: admin, authorityConfig: authority, actorRole: role(admin) }).rpc();
    const record: any = await program.account.batch.fetch(batch);
    const inventoryRecord: any = await program.account.inventory.fetch(manufacturerInventory);
    const centreInventoryRecord: any = await program.account.inventory.fetch(centreInventory);
    const vialOpeningRecord: any = await program.account.vialOpening.fetch(vialOpening);
    const checkpointRecord: any = await program.account.temperatureCheckpoint.fetch(checkpoint);
    expect(record.currentCustodian.toBase58()).eq(distributor.publicKey.toBase58());
    expect(record.recallStatus).eq(true);
    expect(record.activityVersion.toNumber()).eq(7);
    expect(record.quantityTransferCount).eq(2);
    expect(record.vialOpeningCount).eq(1);
    expect(record.temperatureCheckpointCount).eq(1);
    expect(record.dosesConsumedTotal.toNumber()).eq(10);
    expect(inventoryRecord.availableQuantity.toNumber()).eq(0);
    expect(inventoryRecord.totalReceivedQuantity.toNumber()).eq(500);
    expect(centreInventoryRecord.availableQuantity.toNumber()).eq(140);
    expect(centreInventoryRecord.totalReceivedQuantity.toNumber()).eq(150);
    expect(vialOpeningRecord.centre.toBase58()).eq(centre.publicKey.toBase58());
    expect(vialOpeningRecord.usableUntil.sub(vialOpeningRecord.openedAt).toNumber()).eq(3_600);
    expect(vialOpeningRecord.status).deep.eq({ opened: {} });
    expect(checkpointRecord.temperatureTenths).eq(89);
    expect(checkpointRecord.publicFacilityCode).eq("NCR-DIST-A");
    expect(checkpointRecord.status).deep.eq({ outOfRange: {} });
    console.log(JSON.stringify({ batchId, batch: batch.toBase58(), manufacturerInventory: manufacturerInventory.toBase58(), centreInventory: centreInventory.toBase58(), vialOpening: vialOpening.toBase58(), checkpoint: checkpoint.toBase58(), manufacturer: manufacturer.publicKey.toBase58(), distributor: distributor.publicKey.toBase58(), centre: centre.publicKey.toBase58(), registrationSignature, quantityTransferSignature, vialOpeningSignature, consumptionSignature, dispatchSignature, receiptSignature, checkpointSignature, recallSignature }));
  });

  it("holds two disputes independently, credits only the approved count, and restores registration after quorum", async () => {
    const shortage = (await approveBatch(batchId + "-SHORT", true)).batchKey;
    const reportIssue = (await approveBatch(batchId + "-REPORT", true)).batchKey;
    const awaitingActivation = await approveBatch(batchId + "-WAIT", false);
    const newClaim = batchClaim(batchId + "-LATER");

    await dispatch(shortage, 500);
    await dispatch(reportIssue, 500);
    await receipt(shortage, 480);
    await receipt(reportIssue, 500, false);
    expect((await program.account.manufacturerHold.fetch(hold)).openCases).eq(2);
    expect((await program.account.inventory.fetch(distributorInventory(shortage))).availableQuantity.toNumber()).eq(0);
    const forward = program.methods.transferQuantity(new anchor.BN(1)).accounts({
      sourceFacility: distributor.publicKey, sourceRole: role(distributor.publicKey), batch: shortage,
      sourceInventory: distributorInventory(shortage), destinationRole: role(centre.publicKey), destinationFacility: centre.publicKey,
      payer: distributor.publicKey, destinationInventory: inventory(shortage, centre.publicKey)
    }).signers([distributor]);
    await expectRejection(forward.rpc(), "ShipmentLocked");
    await expectRejection(newClaim.submit(), "ManufacturerOnHold");
    await expectRejection(awaitingActivation.register(), "ManufacturerOnHold");
    await expectRejection(shipmentVote(shortage, outsider, true), "InvalidVerifier");

    await shipmentVote(shortage, reviewers[0], true);
    await expectRejection(shipmentVote(shortage, reviewers[0], false), "DuplicateVerificationVote");
    await shipmentVote(shortage, reviewers[1], true);
    expect((await program.account.shipment.fetch(shipmentFor(shortage))).status).deep.eq({ disputed: {} });
    expect((await program.account.inventory.fetch(distributorInventory(shortage))).availableQuantity.toNumber()).eq(0);
    await shipmentVote(shortage, reviewers[2], true);
    const released = await program.account.shipment.fetch(shipmentFor(shortage));
    expect(released.status).deep.eq({ releasedByCouncil: {} });
    expect(released.dispatchedQuantity.toNumber()).eq(500);
    expect(released.receivedQuantity.toNumber()).eq(480);
    expect(released.releasedQuantity.toNumber()).eq(480);
    expect((await program.account.inventory.fetch(distributorInventory(shortage))).availableQuantity.toNumber()).eq(480);
    await forward.rpc();
    await expectRejection(shipmentVote(shortage, reviewers[3], true), "ShipmentStateMismatch");
    expect((await program.account.manufacturerHold.fetch(hold)).openCases).eq(1);
    await expectRejection(awaitingActivation.register(), "ManufacturerOnHold");

    for (const reviewer of reviewers.slice(0, 3)) await shipmentVote(reportIssue, reviewer, false);
    expect((await program.account.shipment.fetch(shipmentFor(reportIssue))).status).deep.eq({ rejectedByCouncil: {} });
    expect((await program.account.inventory.fetch(distributorInventory(reportIssue))).availableQuantity.toNumber()).eq(0);
    expect((await program.account.manufacturerHold.fetch(hold)).openCases).eq(0);
    await awaitingActivation.register();
    await newClaim.submit();
  });
});
