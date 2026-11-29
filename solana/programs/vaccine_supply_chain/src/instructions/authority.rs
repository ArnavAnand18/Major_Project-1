use anchor_lang::prelude::*;
use crate::{constants::*, error::VaccineSupplyChainError, state::{AuthorityConfig, RoleAssignment, SupplyChainRole}};

#[derive(Accounts)]
pub struct InitializeAuthority<'info> {
    #[account(mut)] pub administrator: Signer<'info>,
    #[account(init, payer = administrator, space = 8 + AuthorityConfig::INIT_SPACE, seeds = [AUTHORITY_CONFIG_SEED], bump)]
    pub authority_config: Account<'info, AuthorityConfig>,
    pub system_program: Program<'info, System>,
}
pub fn initialize_authority(ctx: Context<InitializeAuthority>) -> Result<()> {
    let config = &mut ctx.accounts.authority_config;
    config.administrator = ctx.accounts.administrator.key(); config.bump = ctx.bumps.authority_config; Ok(())
}

#[derive(Accounts)]
#[instruction(actor: Pubkey, role: SupplyChainRole)]
pub struct GrantRole<'info> {
    #[account(mut)] pub administrator: Signer<'info>,
    #[account(seeds = [AUTHORITY_CONFIG_SEED], bump = authority_config.bump, has_one = administrator @ VaccineSupplyChainError::UnauthorizedAdministrator)]
    pub authority_config: Account<'info, AuthorityConfig>,
    #[account(init, payer = administrator, space = 8 + RoleAssignment::INIT_SPACE, seeds = [ROLE_ASSIGNMENT_SEED, actor.as_ref()], bump)]
    pub role_assignment: Account<'info, RoleAssignment>,
    pub system_program: Program<'info, System>,
}
pub fn grant_role(ctx: Context<GrantRole>, actor: Pubkey, role: SupplyChainRole) -> Result<()> {
    let assignment = &mut ctx.accounts.role_assignment;
    assignment.actor = actor; assignment.role = role; assignment.bump = ctx.bumps.role_assignment; Ok(())
}
