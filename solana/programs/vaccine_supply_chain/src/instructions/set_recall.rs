use crate::{
    constants::*,
    error::VaccineSupplyChainError,
    state::{AuthorityConfig, Batch, RoleAssignment, SupplyChainRole},
};
use anchor_lang::prelude::*;

#[event]
pub struct BatchRecalled {
    pub batch: Pubkey,
    pub actor: Pubkey,
    pub batch_id: String,
}

#[derive(Accounts)]
pub struct SetRecall<'info> {
    #[account(mut)]
    pub batch: Account<'info, Batch>,
    pub actor: Signer<'info>,
    #[account(seeds = [AUTHORITY_CONFIG_SEED], bump = authority_config.bump)]
    pub authority_config: Account<'info, AuthorityConfig>,
    #[account(seeds = [ROLE_ASSIGNMENT_SEED, actor.key().as_ref()], bump = actor_role.bump)]
    pub actor_role: Account<'info, RoleAssignment>,
}
pub fn set_recall(ctx: Context<SetRecall>) -> Result<()> {
    require!(
        !ctx.accounts.batch.recall_status,
        VaccineSupplyChainError::BatchAlreadyRecalled
    );
    let actor = ctx.accounts.actor.key();
    let is_manufacturer = actor == ctx.accounts.batch.manufacturer
        && ctx.accounts.actor_role.role == SupplyChainRole::Manufacturer;
    let is_administrator = actor == ctx.accounts.authority_config.administrator
        && ctx.accounts.actor_role.role == SupplyChainRole::Administrator;
    require!(
        is_manufacturer || is_administrator,
        VaccineSupplyChainError::UnauthorizedRecall
    );
    ctx.accounts.batch.recall_status = true;
    ctx.accounts.batch.record_lifecycle_action()?;
    emit!(BatchRecalled {
        batch: ctx.accounts.batch.key(),
        actor,
        batch_id: ctx.accounts.batch.batch_id.clone()
    });
    Ok(())
}
