use crate::{
    constants::*,
    error::VaccineSupplyChainError,
    instructions::{shipment::{require_manufacturer_clear, HOLD_SEED}, verification::{BatchReview, REVIEW_SEED}},
    state::{Batch, Inventory, RoleAssignment, SupplyChainRole},
};
use anchor_lang::prelude::*;
use solana_sha256_hasher::hash;

#[derive(AnchorSerialize, AnchorDeserialize, Clone)]
pub struct RegisterBatchArgs {
    pub batch_id: String,
    pub batch_id_digest: [u8; 32],
    pub product_code: String,
    pub manufacture_day: i32,
    pub expiry_day: i32,
    pub initial_quantity: u64,
    pub document_hash: Option<[u8; 32]>,
}

#[event]
pub struct BatchRegistered {
    pub batch: Pubkey,
    pub manufacturer_inventory: Pubkey,
    pub batch_id_digest: [u8; 32],
    pub manufacturer: Pubkey,
    pub initial_quantity: u64,
    pub batch_id: String,
    pub product_code: String,
    pub manufacture_day: i32,
    pub expiry_day: i32,
    pub document_hash: Option<[u8; 32]>,
}

#[derive(Accounts)]
#[instruction(args: RegisterBatchArgs)]
pub struct RegisterBatch<'info> {
    #[account(mut)]
    pub manufacturer: Signer<'info>,
    #[account(seeds = [ROLE_ASSIGNMENT_SEED, manufacturer.key().as_ref()], bump = role_assignment.bump,
        constraint = role_assignment.role == SupplyChainRole::Manufacturer @ VaccineSupplyChainError::UnauthorizedManufacturer)]
    pub role_assignment: Account<'info, RoleAssignment>,
    #[account(mut, has_one = manufacturer,
        seeds = [REVIEW_SEED, manufacturer.key().as_ref(), args.batch_id_digest.as_ref(),
            args.document_hash.unwrap_or_default().as_ref()], bump = review.bump)]
    pub review: Account<'info, BatchReview>,
    /// CHECK: The seeds bind the account and the handler checks its owner and discriminator.
    #[account(seeds = [HOLD_SEED, manufacturer.key().as_ref()], bump)]
    pub manufacturer_hold: UncheckedAccount<'info>,
    #[account(init, payer = manufacturer, space = 8 + Batch::INIT_SPACE,
        seeds = [BATCH_SEED, args.batch_id_digest.as_ref()], bump)]
    pub batch: Account<'info, Batch>,
    #[account(init, payer = manufacturer, space = 8 + Inventory::INIT_SPACE,
        seeds = [INVENTORY_SEED, batch.key().as_ref(), manufacturer.key().as_ref()], bump)]
    pub manufacturer_inventory: Account<'info, Inventory>,
    pub system_program: Program<'info, System>,
}
pub fn register_batch(ctx: Context<RegisterBatch>, args: RegisterBatchArgs) -> Result<()> {
    require_manufacturer_clear(&ctx.accounts.manufacturer_hold.to_account_info())?;
    ctx.accounts.review.require_approved(&args, Clock::get()?.unix_timestamp)?;
    ctx.accounts.review.activated = true;
    Batch::validate_registration(
        &args.batch_id,
        &args.product_code,
        args.manufacture_day,
        args.expiry_day,
        args.initial_quantity,
    )?;
    Inventory::validate_initial_quantity(args.initial_quantity)?;
    require!(
        hash(args.batch_id.as_bytes()).to_bytes() == args.batch_id_digest,
        VaccineSupplyChainError::BatchIdDigestMismatch
    );
    let batch = &mut ctx.accounts.batch;
    batch.batch_id = args.batch_id;
    batch.product_code = args.product_code;
    batch.manufacture_day = args.manufacture_day;
    batch.expiry_day = args.expiry_day;
    batch.initial_quantity = args.initial_quantity;
    batch.manufacturer = ctx.accounts.manufacturer.key();
    batch.current_custodian = ctx.accounts.manufacturer.key();
    batch.recall_status = false;
    batch.document_hash = args.document_hash;
    batch.bump = ctx.bumps.batch;
    batch.account_version = Batch::version();
    batch.activity_version = 0;
    batch.temperature_checkpoint_count = 0;
    batch.quantity_transfer_count = 0;
    batch.vial_opening_count = 0;
    batch.doses_consumed_total = 0;
    batch.reserved = [0; 2];
    let inventory = &mut ctx.accounts.manufacturer_inventory;
    inventory.batch = batch.key();
    inventory.facility = ctx.accounts.manufacturer.key();
    inventory.available_quantity = batch.initial_quantity;
    inventory.total_received_quantity = batch.initial_quantity;
    inventory.bump = ctx.bumps.manufacturer_inventory;
    inventory.account_version = Inventory::version();
    emit!(BatchRegistered {
        batch: batch.key(),
        manufacturer_inventory: inventory.key(),
        batch_id_digest: args.batch_id_digest,
        manufacturer: batch.manufacturer,
        initial_quantity: batch.initial_quantity,
        batch_id: batch.batch_id.clone(),
        product_code: batch.product_code.clone(),
        manufacture_day: batch.manufacture_day,
        expiry_day: batch.expiry_day,
        document_hash: batch.document_hash,
    });
    Ok(())
}
