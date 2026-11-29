use anchor_lang::prelude::*;

use crate::{
    constants::*,
    error::VaccineSupplyChainError,
    instructions::shipment::require_batch_unlocked,
    state::{Batch, Inventory, RoleAssignment, SupplyChainRole},
};

/// Immutable event evidence for a quantity movement between two facilities.
#[event]
pub struct QuantityTransferred {
    pub batch: Pubkey,
    pub source_facility: Pubkey,
    pub destination_facility: Pubkey,
    pub quantity: u64,
    pub source_available_after: u64,
    pub destination_available_after: u64,
    pub destination_total_received_after: u64,
}

#[derive(Accounts)]
pub struct TransferQuantity<'info> {
    pub source_facility: Signer<'info>,
    #[account(
        seeds = [ROLE_ASSIGNMENT_SEED, source_facility.key().as_ref()],
        bump = source_role.bump,
    )]
    pub source_role: Account<'info, RoleAssignment>,
    #[account(mut)]
    pub batch: Account<'info, Batch>,
    #[account(
        mut,
        seeds = [INVENTORY_SEED, batch.key().as_ref(), source_facility.key().as_ref()],
        bump = source_inventory.bump,
        constraint = source_inventory.batch == batch.key() @ VaccineSupplyChainError::InvalidInventoryAccount,
        constraint = source_inventory.facility == source_facility.key() @ VaccineSupplyChainError::InvalidInventoryAccount,
    )]
    pub source_inventory: Account<'info, Inventory>,
    #[account(
        seeds = [ROLE_ASSIGNMENT_SEED, destination_facility.key().as_ref()],
        bump = destination_role.bump,
    )]
    pub destination_role: Account<'info, RoleAssignment>,
    /// CHECK: Its key is checked against `destination_role.actor`; no account data is read.
    pub destination_facility: UncheckedAccount<'info>,
    #[account(mut)]
    pub payer: Signer<'info>,
    #[account(
        init_if_needed,
        payer = payer,
        space = 8 + Inventory::INIT_SPACE,
        seeds = [INVENTORY_SEED, batch.key().as_ref(), destination_facility.key().as_ref()],
        bump,
    )]
    pub destination_inventory: Account<'info, Inventory>,
    pub system_program: Program<'info, System>,
}

pub fn transfer_quantity(ctx: Context<TransferQuantity>, quantity: u64) -> Result<()> {
    require_batch_unlocked(&ctx.accounts.batch)?;
    require!(
        ctx.accounts.source_facility.key() != ctx.accounts.batch.manufacturer
            && ctx.accounts.source_role.role != SupplyChainRole::Manufacturer,
        VaccineSupplyChainError::ShipmentRequired
    );
    require!(
        quantity > 0,
        VaccineSupplyChainError::InvalidTransferQuantity
    );
    require!(
        !ctx.accounts.batch.recall_status,
        VaccineSupplyChainError::RecalledBatchTransfer
    );
    require!(
        matches!(
            ctx.accounts.source_role.role,
            SupplyChainRole::Manufacturer
                | SupplyChainRole::Distributor
                | SupplyChainRole::VaccinationCentre
        ),
        VaccineSupplyChainError::UnauthorizedCustodyTransfer
    );
    require!(
        ctx.accounts.destination_role.actor == ctx.accounts.destination_facility.key()
            && ctx.accounts.destination_facility.key() != ctx.accounts.source_facility.key()
            && matches!(
                ctx.accounts.destination_role.role,
                SupplyChainRole::Distributor | SupplyChainRole::VaccinationCentre
            ),
        VaccineSupplyChainError::InvalidTransferDestination
    );

    let batch_key = ctx.accounts.batch.key();
    let destination_key = ctx.accounts.destination_facility.key();
    let destination = &mut ctx.accounts.destination_inventory;
    if destination.batch == Pubkey::default() {
        destination.batch = batch_key;
        destination.facility = destination_key;
        destination.available_quantity = 0;
        destination.total_received_quantity = 0;
        destination.bump = ctx.bumps.destination_inventory;
        destination.account_version = Inventory::version();
    } else {
        require!(
            destination.batch == batch_key && destination.facility == destination_key,
            VaccineSupplyChainError::InvalidInventoryAccount
        );
    }

    let source = &mut ctx.accounts.source_inventory;
    source.available_quantity = source
        .available_quantity
        .checked_sub(quantity)
        .ok_or(VaccineSupplyChainError::InsufficientInventory)?;
    destination.available_quantity = destination
        .available_quantity
        .checked_add(quantity)
        .ok_or(VaccineSupplyChainError::InventoryArithmeticOverflow)?;
    destination.total_received_quantity = destination
        .total_received_quantity
        .checked_add(quantity)
        .ok_or(VaccineSupplyChainError::InventoryArithmeticOverflow)?;
    ctx.accounts.batch.record_quantity_transfer()?;

    emit!(QuantityTransferred {
        batch: batch_key,
        source_facility: ctx.accounts.source_facility.key(),
        destination_facility: destination_key,
        quantity,
        source_available_after: source.available_quantity,
        destination_available_after: destination.available_quantity,
        destination_total_received_after: destination.total_received_quantity,
    });
    Ok(())
}
