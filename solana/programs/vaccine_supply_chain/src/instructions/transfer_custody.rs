use crate::{
    constants::*,
    error::VaccineSupplyChainError,
    instructions::shipment::require_batch_unlocked,
    state::{Batch, RoleAssignment, SupplyChainRole},
};
use anchor_lang::prelude::*;

#[event]
pub struct CustodyTransferred {
    pub batch: Pubkey,
    pub previous_custodian: Pubkey,
    pub next_custodian: Pubkey,
    pub initial_quantity: u64,
    pub expiry_day: i32,
    pub batch_id: String,
}

#[derive(Accounts)]
pub struct TransferCustody<'info> {
    #[account(mut, has_one = current_custodian @ VaccineSupplyChainError::UnauthorizedCustodyTransfer)]
    pub batch: Account<'info, Batch>,
    pub current_custodian: Signer<'info>,
    #[account(seeds = [ROLE_ASSIGNMENT_SEED, current_custodian.key().as_ref()], bump = current_role.bump)]
    pub current_role: Account<'info, RoleAssignment>,
    #[account(seeds = [ROLE_ASSIGNMENT_SEED, next_custodian.key().as_ref()], bump = next_role.bump)]
    pub next_role: Account<'info, RoleAssignment>,
    /// CHECK: validated against next_role.actor and used only as a public key.
    pub next_custodian: UncheckedAccount<'info>,
}
pub fn transfer_custody(ctx: Context<TransferCustody>) -> Result<()> {
    require_batch_unlocked(&ctx.accounts.batch)?;
    require!(!ctx.accounts.batch.recall_status, VaccineSupplyChainError::RecalledBatchTransfer);
    require!(
        ctx.accounts.current_custodian.key() != ctx.accounts.batch.manufacturer
            && ctx.accounts.current_role.role != SupplyChainRole::Manufacturer,
        VaccineSupplyChainError::ShipmentRequired
    );
    require!(
        matches!(
            ctx.accounts.current_role.role,
            SupplyChainRole::Manufacturer
                | SupplyChainRole::Distributor
                | SupplyChainRole::VaccinationCentre
        ),
        VaccineSupplyChainError::UnauthorizedCustodyTransfer
    );
    require!(
        ctx.accounts.next_role.actor == ctx.accounts.next_custodian.key()
            && ctx.accounts.next_custodian.key() != ctx.accounts.current_custodian.key()
            && matches!(
                ctx.accounts.next_role.role,
                SupplyChainRole::Distributor | SupplyChainRole::VaccinationCentre
            ),
        VaccineSupplyChainError::InvalidTransferDestination
    );
    let previous = ctx.accounts.batch.current_custodian;
    let next = ctx.accounts.next_custodian.key();
    ctx.accounts.batch.current_custodian = next;
    ctx.accounts.batch.record_lifecycle_action()?;
    emit!(CustodyTransferred {
        batch: ctx.accounts.batch.key(),
        previous_custodian: previous,
        next_custodian: next,
        initial_quantity: ctx.accounts.batch.initial_quantity,
        expiry_day: ctx.accounts.batch.expiry_day,
        batch_id: ctx.accounts.batch.batch_id.clone(),
    });
    Ok(())
}
