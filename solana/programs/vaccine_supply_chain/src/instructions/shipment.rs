use anchor_lang::prelude::*;

use crate::{
    constants::{INVENTORY_SEED, ROLE_ASSIGNMENT_SEED},
    error::VaccineSupplyChainError as Error,
    instructions::{
        transfer_custody::CustodyTransferred,
        transfer_quantity::QuantityTransferred,
        verification::{VerifierCouncil, COUNCIL_SEED, QUORUM},
    },
    state::{Batch, Inventory, RoleAssignment, SupplyChainRole},
};

pub const HOLD_SEED: &[u8] = b"manufacturer_hold";
pub const SHIPMENT_SEED: &[u8] = b"shipment";
const SHIPMENT_LOCKED: u8 = 1;

pub fn require_batch_unlocked(batch: &Batch) -> Result<()> {
    require!(batch.reserved[0] != SHIPMENT_LOCKED, Error::ShipmentLocked);
    Ok(())
}

#[account]
#[derive(InitSpace)]
pub struct ManufacturerHold {
    pub open_cases: u32,
}

pub fn require_manufacturer_clear(account: &AccountInfo<'_>) -> Result<()> {
    if account.owner == &anchor_lang::system_program::ID && account.data_is_empty() {
        return Ok(());
    }
    require_keys_eq!(*account.owner, crate::ID, Error::InvalidManufacturerHold);
    let data = account.try_borrow_data()?;
    let hold = ManufacturerHold::try_deserialize(&mut data.as_ref())?;
    require!(hold.open_cases == 0, Error::ManufacturerOnHold);
    Ok(())
}

#[derive(AnchorSerialize, AnchorDeserialize, Clone, Copy, InitSpace, PartialEq, Eq)]
pub enum ShipmentStatus {
    InTransit,
    Disputed,
    Matched,
    ReleasedByCouncil,
    RejectedByCouncil,
}

#[account]
#[derive(InitSpace)]
pub struct Shipment {
    pub batch: Pubkey,
    pub manufacturer: Pubkey,
    pub distributor: Pubkey,
    pub dispatched_quantity: u64,
    pub received_quantity: u64,
    pub released_quantity: u64,
    pub dispatch_evidence_hash: [u8; 32],
    pub receipt_evidence_hash: [u8; 32],
    pub dispatched_at: i64,
    pub received_at: i64,
    pub resolved_at: i64,
    pub status: ShipmentStatus,
    pub reports_match: bool,
    pub release_votes: u8,
    pub reject_votes: u8,
    pub bump: u8,
}

impl Shipment {
    fn vote(&mut self, member: usize, approve_release: bool) -> Result<bool> {
        require!(self.status == ShipmentStatus::Disputed, Error::ShipmentStateMismatch);
        let bit = 1u8 << member;
        require!((self.release_votes | self.reject_votes) & bit == 0, Error::DuplicateVerificationVote);
        let votes = if approve_release { &mut self.release_votes } else { &mut self.reject_votes };
        *votes |= bit;
        Ok(votes.count_ones() >= QUORUM)
    }

}

#[event]
pub struct ShipmentDispatched {
    pub shipment: Pubkey,
    pub batch: Pubkey,
    pub manufacturer: Pubkey,
    pub distributor: Pubkey,
    pub quantity: u64,
    pub evidence_hash: [u8; 32],
}

#[event]
pub struct ShipmentReceiptRecorded {
    pub shipment: Pubkey,
    pub distributor: Pubkey,
    pub received_quantity: u64,
    pub evidence_hash: [u8; 32],
    pub reports_match: bool,
    pub disputed: bool,
}

#[event]
pub struct ShipmentResolutionVote {
    pub shipment: Pubkey,
    pub verifier: Pubkey,
    pub approve_release: bool,
}

#[event]
pub struct ShipmentReleased {
    pub shipment: Pubkey,
    pub released_quantity: u64,
    pub unreleased_quantity: u64,
}

#[derive(Accounts)]
pub struct DispatchShipment<'info> {
    #[account(mut)]
    pub manufacturer: Signer<'info>,
    #[account(seeds = [ROLE_ASSIGNMENT_SEED, manufacturer.key().as_ref()], bump = manufacturer_role.bump,
        constraint = manufacturer_role.role == SupplyChainRole::Manufacturer @ Error::UnauthorizedManufacturer)]
    pub manufacturer_role: Account<'info, RoleAssignment>,
    #[account(mut, has_one = manufacturer)]
    pub batch: Account<'info, Batch>,
    #[account(mut, seeds = [INVENTORY_SEED, batch.key().as_ref(), manufacturer.key().as_ref()], bump = source_inventory.bump,
        constraint = source_inventory.batch == batch.key() && source_inventory.facility == manufacturer.key() @ Error::InvalidInventoryAccount)]
    pub source_inventory: Account<'info, Inventory>,
    /// CHECK: The distributor role PDA binds this destination key.
    pub distributor: UncheckedAccount<'info>,
    #[account(seeds = [ROLE_ASSIGNMENT_SEED, distributor.key().as_ref()], bump = distributor_role.bump,
        constraint = distributor_role.role == SupplyChainRole::Distributor @ Error::InvalidTransferDestination)]
    pub distributor_role: Account<'info, RoleAssignment>,
    #[account(init, payer = manufacturer, space = 8 + Shipment::INIT_SPACE,
        seeds = [SHIPMENT_SEED, batch.key().as_ref()], bump)]
    pub shipment: Account<'info, Shipment>,
    pub system_program: Program<'info, System>,
}

pub fn dispatch_shipment(ctx: Context<DispatchShipment>, expected_quantity: u64, evidence_hash: [u8; 32]) -> Result<()> {
    require!(evidence_hash != [0; 32], Error::VerificationEvidenceRequired);
    let batch = &mut ctx.accounts.batch;
    require_keys_eq!(batch.current_custodian, ctx.accounts.manufacturer.key(), Error::UnauthorizedCustodyTransfer);
    require!(!batch.recall_status, Error::RecalledBatchTransfer);
    require_batch_unlocked(batch)?;
    let source = &mut ctx.accounts.source_inventory;
    let dispatched_quantity = source.available_quantity;
    require!(dispatched_quantity > 0 && dispatched_quantity == expected_quantity, Error::ShipmentQuantityChanged);
    source.available_quantity = 0;
    batch.reserved[0] = SHIPMENT_LOCKED;
    batch.record_lifecycle_action()?;

    let shipment = &mut ctx.accounts.shipment;
    shipment.batch = batch.key();
    shipment.manufacturer = ctx.accounts.manufacturer.key();
    shipment.distributor = ctx.accounts.distributor.key();
    shipment.dispatched_quantity = dispatched_quantity;
    shipment.dispatch_evidence_hash = evidence_hash;
    shipment.dispatched_at = Clock::get()?.unix_timestamp;
    shipment.status = ShipmentStatus::InTransit;
    shipment.bump = ctx.bumps.shipment;
    emit!(ShipmentDispatched {
        shipment: shipment.key(), batch: shipment.batch, manufacturer: shipment.manufacturer,
        distributor: shipment.distributor, quantity: dispatched_quantity, evidence_hash,
    });
    Ok(())
}

#[derive(Accounts)]
pub struct RecordShipmentReceipt<'info> {
    #[account(mut)]
    pub distributor: Signer<'info>,
    #[account(seeds = [ROLE_ASSIGNMENT_SEED, distributor.key().as_ref()], bump = distributor_role.bump,
        constraint = distributor_role.role == SupplyChainRole::Distributor @ Error::InvalidTransferDestination)]
    pub distributor_role: Account<'info, RoleAssignment>,
    #[account(mut)]
    pub batch: Account<'info, Batch>,
    #[account(mut, has_one = batch, has_one = distributor @ Error::ShipmentWrongDistributor,
        seeds = [SHIPMENT_SEED, batch.key().as_ref()], bump = shipment.bump)]
    pub shipment: Account<'info, Shipment>,
    #[account(init_if_needed, payer = distributor, space = 8 + ManufacturerHold::INIT_SPACE,
        seeds = [HOLD_SEED, shipment.manufacturer.as_ref()], bump)]
    pub manufacturer_hold: Account<'info, ManufacturerHold>,
    #[account(init_if_needed, payer = distributor, space = 8 + Inventory::INIT_SPACE,
        seeds = [INVENTORY_SEED, batch.key().as_ref(), distributor.key().as_ref()], bump)]
    pub destination_inventory: Account<'info, Inventory>,
    pub system_program: Program<'info, System>,
}

pub fn record_shipment_receipt(ctx: Context<RecordShipmentReceipt>, received_quantity: u64, evidence_hash: [u8; 32], reports_match: bool) -> Result<()> {
    require!(evidence_hash != [0; 32], Error::VerificationEvidenceRequired);
    let shipment = &mut ctx.accounts.shipment;
    require!(shipment.status == ShipmentStatus::InTransit, Error::ShipmentStateMismatch);
    let inventory = &mut ctx.accounts.destination_inventory;
    if inventory.batch == Pubkey::default() {
        inventory.batch = shipment.batch;
        inventory.facility = shipment.distributor;
        inventory.bump = ctx.bumps.destination_inventory;
        inventory.account_version = Inventory::version();
    }
    require!(inventory.batch == shipment.batch && inventory.facility == shipment.distributor, Error::InvalidInventoryAccount);
    shipment.received_quantity = received_quantity;
    shipment.receipt_evidence_hash = evidence_hash;
    shipment.received_at = Clock::get()?.unix_timestamp;

    shipment.reports_match = reports_match;
    let disputed = !reports_match || received_quantity != shipment.dispatched_quantity;
    emit!(ShipmentReceiptRecorded {
        shipment: shipment.key(), distributor: shipment.distributor, received_quantity, evidence_hash, reports_match, disputed,
    });
    if disputed {
        shipment.status = ShipmentStatus::Disputed;
        let hold = &mut ctx.accounts.manufacturer_hold;
        hold.open_cases = hold.open_cases.checked_add(1).ok_or(Error::InvalidManufacturerHold)?;
        return ctx.accounts.batch.record_lifecycle_action();
    }
    shipment.status = ShipmentStatus::Matched;
    release(&mut ctx.accounts.batch, shipment, inventory, received_quantity)
}

#[derive(Accounts)]
pub struct VoteShipmentDispute<'info> {
    pub verifier: Signer<'info>,
    #[account(seeds = [COUNCIL_SEED], bump = council.bump)]
    pub council: Account<'info, VerifierCouncil>,
    #[account(mut)]
    pub batch: Account<'info, Batch>,
    #[account(mut, has_one = batch, seeds = [SHIPMENT_SEED, batch.key().as_ref()], bump = shipment.bump)]
    pub shipment: Account<'info, Shipment>,
    #[account(mut, seeds = [HOLD_SEED, shipment.manufacturer.as_ref()], bump)]
    pub manufacturer_hold: Account<'info, ManufacturerHold>,
    #[account(mut, seeds = [INVENTORY_SEED, batch.key().as_ref(), shipment.distributor.as_ref()], bump = destination_inventory.bump,
        constraint = destination_inventory.batch == batch.key() && destination_inventory.facility == shipment.distributor @ Error::InvalidInventoryAccount)]
    pub destination_inventory: Account<'info, Inventory>,
}

pub fn vote_shipment_dispute(ctx: Context<VoteShipmentDispute>, approve_release: bool) -> Result<()> {
    let verifier = ctx.accounts.verifier.key();
    let member = ctx.accounts.council.member_index(verifier)?;
    let shipment = &mut ctx.accounts.shipment;
    require!(verifier != shipment.manufacturer && verifier != shipment.distributor, Error::InvalidVerifier);
    let releasable = shipment.received_quantity.min(shipment.dispatched_quantity);
    require!(!approve_release || releasable > 0, Error::InsufficientInventory);
    let decided = shipment.vote(member, approve_release)?;
    emit!(ShipmentResolutionVote { shipment: shipment.key(), verifier, approve_release });
    if decided {
        let hold = &mut ctx.accounts.manufacturer_hold;
        hold.open_cases = hold.open_cases.checked_sub(1).ok_or(Error::InvalidManufacturerHold)?;
        shipment.status = if approve_release { ShipmentStatus::ReleasedByCouncil } else { ShipmentStatus::RejectedByCouncil };
        let quantity = if approve_release { releasable } else { 0 };
        release(&mut ctx.accounts.batch, shipment, &mut ctx.accounts.destination_inventory, quantity)?;
    }
    Ok(())
}

fn release(batch: &mut Account<'_, Batch>, shipment: &mut Account<'_, Shipment>, inventory: &mut Inventory, quantity: u64) -> Result<()> {
    inventory.available_quantity = inventory.available_quantity.checked_add(quantity).ok_or(Error::InventoryArithmeticOverflow)?;
    inventory.total_received_quantity = inventory.total_received_quantity.checked_add(quantity).ok_or(Error::InventoryArithmeticOverflow)?;
    shipment.released_quantity = quantity;
    shipment.resolved_at = Clock::get()?.unix_timestamp;
    batch.reserved[0] = 0;

    if quantity > 0 {
        batch.current_custodian = shipment.distributor;
        batch.record_quantity_transfer()?;
        emit!(CustodyTransferred {
            batch: shipment.batch, previous_custodian: shipment.manufacturer, next_custodian: shipment.distributor,
            initial_quantity: batch.initial_quantity, expiry_day: batch.expiry_day, batch_id: batch.batch_id.clone(),
        });
        emit!(QuantityTransferred {
            batch: shipment.batch, source_facility: shipment.manufacturer, destination_facility: shipment.distributor,
            quantity, source_available_after: 0, destination_available_after: inventory.available_quantity,
            destination_total_received_after: inventory.total_received_quantity,
        });
    } else {
        batch.record_lifecycle_action()?;
    }

    emit!(ShipmentReleased {
        shipment: shipment.key(), released_quantity: quantity, unreleased_quantity: shipment.dispatched_quantity - quantity,
    });
    Ok(())
}
