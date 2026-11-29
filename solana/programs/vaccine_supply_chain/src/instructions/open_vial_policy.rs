use anchor_lang::prelude::*;

use crate::{
    constants::*,
    error::VaccineSupplyChainError,
    state::{AuthorityConfig, OpenVialPolicy},
};

#[event]
pub struct OpenVialPolicySet {
    pub administrator: Pubkey,
    pub usable_seconds: i64,
}

#[derive(Accounts)]
pub struct InitializeOpenVialPolicy<'info> {
    #[account(mut)]
    pub administrator: Signer<'info>,
    #[account(
        seeds = [AUTHORITY_CONFIG_SEED],
        bump = authority_config.bump,
        has_one = administrator @ VaccineSupplyChainError::UnauthorizedOpenVialPolicy,
    )]
    pub authority_config: Account<'info, AuthorityConfig>,
    #[account(
        init,
        payer = administrator,
        space = 8 + OpenVialPolicy::INIT_SPACE,
        seeds = [OPEN_VIAL_POLICY_SEED],
        bump,
    )]
    pub open_vial_policy: Account<'info, OpenVialPolicy>,
    pub system_program: Program<'info, System>,
}

#[derive(Accounts)]
pub struct SetOpenVialPolicy<'info> {
    pub administrator: Signer<'info>,
    #[account(
        seeds = [AUTHORITY_CONFIG_SEED],
        bump = authority_config.bump,
        has_one = administrator @ VaccineSupplyChainError::UnauthorizedOpenVialPolicy,
    )]
    pub authority_config: Account<'info, AuthorityConfig>,
    #[account(mut, seeds = [OPEN_VIAL_POLICY_SEED], bump = open_vial_policy.bump)]
    pub open_vial_policy: Account<'info, OpenVialPolicy>,
}

pub fn initialize_open_vial_policy(
    ctx: Context<InitializeOpenVialPolicy>,
    usable_seconds: i64,
) -> Result<()> {
    OpenVialPolicy::validate_usable_seconds(usable_seconds)?;
    let policy = &mut ctx.accounts.open_vial_policy;
    policy.usable_seconds = usable_seconds;
    policy.bump = ctx.bumps.open_vial_policy;
    policy.account_version = OpenVialPolicy::version();
    emit!(OpenVialPolicySet {
        administrator: ctx.accounts.administrator.key(),
        usable_seconds,
    });
    Ok(())
}

pub fn set_open_vial_policy(ctx: Context<SetOpenVialPolicy>, usable_seconds: i64) -> Result<()> {
    OpenVialPolicy::validate_usable_seconds(usable_seconds)?;
    ctx.accounts.open_vial_policy.usable_seconds = usable_seconds;
    emit!(OpenVialPolicySet {
        administrator: ctx.accounts.administrator.key(),
        usable_seconds,
    });
    Ok(())
}
