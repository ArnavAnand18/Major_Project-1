use anchor_lang::prelude::*;

use crate::{
    constants::*,
    error::VaccineSupplyChainError,
    state::{Batch, Inventory, RoleAssignment, SupplyChainRole, VialOpening, VialOpeningStatus},
};

const SECONDS_PER_DAY: i64 = 86_400;

#[event]
pub struct DosesConsumed {
    pub batch: Pubkey,
    pub centre: Pubkey,
    pub vial_opening: Pubkey,
    pub quantity: u64,
    pub available_quantity_after: u64,
    pub consumed_at: i64,
}

#[derive(Accounts)]
pub struct ConsumeDoses<'info> {
    pub centre: Signer<'info>,
    #[account(
        seeds = [ROLE_ASSIGNMENT_SEED, centre.key().as_ref()],
        bump = centre_role.bump,
        constraint = centre_role.role == SupplyChainRole::VaccinationCentre @ VaccineSupplyChainError::UnauthorizedDoseConsumption,
    )]
    pub centre_role: Account<'info, RoleAssignment>,
    #[account(mut)]
    pub batch: Account<'info, Batch>,
    #[account(
        mut,
        seeds = [INVENTORY_SEED, batch.key().as_ref(), centre.key().as_ref()],
        bump = centre_inventory.bump,
        constraint = centre_inventory.batch == batch.key() @ VaccineSupplyChainError::InvalidInventoryAccount,
        constraint = centre_inventory.facility == centre.key() @ VaccineSupplyChainError::InvalidInventoryAccount,
    )]
    pub centre_inventory: Account<'info, Inventory>,
    #[account(
        seeds = [VIAL_OPENING_SEED, batch.key().as_ref(), centre.key().as_ref(), vial_opening.opening_digest.as_ref()],
        bump = vial_opening.bump,
        constraint = vial_opening.batch == batch.key() @ VaccineSupplyChainError::InvalidInventoryAccount,
        constraint = vial_opening.centre == centre.key() @ VaccineSupplyChainError::InvalidInventoryAccount,
        constraint = vial_opening.status == VialOpeningStatus::Opened @ VaccineSupplyChainError::InvalidInventoryAccount,
    )]
    pub vial_opening: Account<'info, VialOpening>,
}

pub fn consume_doses(ctx: Context<ConsumeDoses>, quantity: u64) -> Result<()> {
    require!(
        quantity > 0,
        VaccineSupplyChainError::InvalidTransferQuantity
    );
    require!(
        !ctx.accounts.batch.recall_status,
        VaccineSupplyChainError::RecalledBatchTransfer
    );
    let consumed_at = Clock::get()?.unix_timestamp;
    let current_day = consumed_at.div_euclid(SECONDS_PER_DAY);
    require!(
        current_day <= i64::from(ctx.accounts.batch.expiry_day),
        VaccineSupplyChainError::ExpiredBatchConsumption
    );
    require!(
        consumed_at <= ctx.accounts.vial_opening.usable_until,
        VaccineSupplyChainError::ExpiredVialOpening
    );
    let inventory = &mut ctx.accounts.centre_inventory;
    inventory.available_quantity = inventory
        .available_quantity
        .checked_sub(quantity)
        .ok_or(VaccineSupplyChainError::InsufficientInventory)?;
    ctx.accounts.batch.record_dose_consumption(quantity)?;

    emit!(DosesConsumed {
        batch: ctx.accounts.batch.key(),
        centre: ctx.accounts.centre.key(),
        vial_opening: ctx.accounts.vial_opening.key(),
        quantity,
        available_quantity_after: inventory.available_quantity,
        consumed_at,
    });
    Ok(())
}
