use anchor_lang::prelude::*;

use crate::{
    constants::*,
    error::VaccineSupplyChainError,
    state::{
        Batch, Inventory, OpenVialPolicy, RoleAssignment, SupplyChainRole, VialOpening,
        VialOpeningStatus,
    },
};

#[event]
pub struct VialOpeningRecorded {
    pub vial_opening: Pubkey,
    pub batch: Pubkey,
    pub centre: Pubkey,
    pub opener: Pubkey,
    pub opened_at: i64,
    pub usable_until: i64,
    pub status: VialOpeningStatus,
}

#[derive(Accounts)]
#[instruction(opening_nonce: [u8; 32])]
pub struct RecordVialOpening<'info> {
    pub centre: Signer<'info>,
    #[account(
        seeds = [ROLE_ASSIGNMENT_SEED, centre.key().as_ref()],
        bump = centre_role.bump,
        constraint = centre_role.role == SupplyChainRole::VaccinationCentre @ VaccineSupplyChainError::UnauthorizedVialOpening,
    )]
    pub centre_role: Account<'info, RoleAssignment>,
    #[account(mut)]
    pub batch: Account<'info, Batch>,
    #[account(
        seeds = [INVENTORY_SEED, batch.key().as_ref(), centre.key().as_ref()],
        bump = centre_inventory.bump,
        constraint = centre_inventory.batch == batch.key() @ VaccineSupplyChainError::InvalidInventoryAccount,
        constraint = centre_inventory.facility == centre.key() @ VaccineSupplyChainError::InvalidInventoryAccount,
    )]
    pub centre_inventory: Account<'info, Inventory>,
    #[account(seeds = [OPEN_VIAL_POLICY_SEED], bump = open_vial_policy.bump)]
    pub open_vial_policy: Account<'info, OpenVialPolicy>,
    #[account(mut)]
    pub payer: Signer<'info>,
    #[account(
        init,
        payer = payer,
        space = 8 + VialOpening::INIT_SPACE,
        seeds = [VIAL_OPENING_SEED, batch.key().as_ref(), centre.key().as_ref(), opening_nonce.as_ref()],
        bump,
    )]
    pub vial_opening: Account<'info, VialOpening>,
    pub system_program: Program<'info, System>,
}

pub fn record_vial_opening(ctx: Context<RecordVialOpening>, opening_nonce: [u8; 32]) -> Result<()> {
    require!(
        !ctx.accounts.batch.recall_status,
        VaccineSupplyChainError::RecalledBatchVialOpening
    );
    require!(
        ctx.accounts.centre_inventory.available_quantity > 0,
        VaccineSupplyChainError::NoAvailableInventory
    );
    OpenVialPolicy::validate_usable_seconds(ctx.accounts.open_vial_policy.usable_seconds)?;
    let opened_at = Clock::get()?.unix_timestamp;
    let usable_until = opened_at
        .checked_add(ctx.accounts.open_vial_policy.usable_seconds)
        .ok_or(VaccineSupplyChainError::OpenVialPolicyTimeOverflow)?;
    VialOpening::validate_window(opened_at, usable_until)?;

    let opening = &mut ctx.accounts.vial_opening;
    opening.batch = ctx.accounts.batch.key();
    opening.centre = ctx.accounts.centre.key();
    opening.opener = ctx.accounts.centre.key();
    opening.opening_digest = opening_nonce;
    opening.opened_at = opened_at;
    opening.usable_until = usable_until;
    opening.status = VialOpeningStatus::Opened;
    opening.bump = ctx.bumps.vial_opening;
    opening.account_version = VialOpening::version();
    ctx.accounts.batch.record_vial_opening()?;

    emit!(VialOpeningRecorded {
        vial_opening: opening.key(),
        batch: opening.batch,
        centre: opening.centre,
        opener: opening.opener,
        opened_at: opening.opened_at,
        usable_until: opening.usable_until,
        status: opening.status,
    });
    Ok(())
}
