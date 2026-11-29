use anchor_lang::prelude::*;
use solana_sha256_hasher::hash;

use crate::{
    constants::{AUTHORITY_CONFIG_SEED, ROLE_ASSIGNMENT_SEED},
    error::VaccineSupplyChainError as Error,
    instructions::{register_batch::RegisterBatchArgs, shipment::{require_manufacturer_clear, HOLD_SEED}},
    state::{AuthorityConfig, Batch, RoleAssignment, SupplyChainRole},
};

pub const COUNCIL_SEED: &[u8] = b"verifier_council";
pub const REVIEW_SEED: &[u8] = b"batch_review";
const VERIFIERS: usize = 5;
pub(crate) const QUORUM: u32 = 3;
const REVIEW_SECONDS: i64 = 7 * 24 * 60 * 60;

#[account]
#[derive(InitSpace)]
pub struct VerifierCouncil {
    pub members: [Pubkey; VERIFIERS],
    pub bump: u8,
}

impl VerifierCouncil {
    pub(crate) fn member_index(&self, signer: Pubkey) -> Result<usize> {
        self.members.iter().position(|key| *key == signer).ok_or_else(|| error!(Error::InvalidVerifier))
    }
}

#[account]
#[derive(InitSpace)]
pub struct BatchReview {
    pub manufacturer: Pubkey,
    pub batch_digest: [u8; 32],
    pub evidence_hash: [u8; 32],
    pub claim_hash: [u8; 32],
    pub deadline: i64,
    pub approved: u8,
    pub rejected: u8,
    pub rejection_reasons: [u8; VERIFIERS],
    pub withdrawn: bool,
    pub activated: bool,
    pub bump: u8,
    #[max_len(64)]
    pub batch_id: String,
    #[max_len(32)]
    pub product_code: String,
    pub manufacture_day: i32,
    pub expiry_day: i32,
    pub initial_quantity: u64,
}

impl BatchReview {
    fn vote(&mut self, member: usize, approve: bool, reason: u8, now: i64) -> Result<()> {
        require!(
            !self.withdrawn && !self.activated && now <= self.deadline
                && self.approved.count_ones() < QUORUM && self.rejected.count_ones() < QUORUM,
            Error::VerificationClosed
        );
        let bit = 1u8 << member;
        require!((self.approved | self.rejected) & bit == 0, Error::DuplicateVerificationVote);
        if approve {
            require!(reason == 0, Error::InvalidVerificationReason);
            self.approved |= bit;
        } else {
            require!((1..=4).contains(&reason), Error::InvalidVerificationReason);
            self.rejected |= bit;
            self.rejection_reasons[member] = reason;
        }
        Ok(())
    }

    pub fn require_approved(&self, args: &RegisterBatchArgs, now: i64) -> Result<()> {
        require!(
            !self.withdrawn && !self.activated && now <= self.deadline && self.approved.count_ones() >= QUORUM,
            Error::BatchApprovalRequired
        );
        require!(self.claim_hash == claim_hash(args)?, Error::VerificationClaimMismatch);
        Ok(())
    }
}

fn claim_hash(args: &RegisterBatchArgs) -> Result<[u8; 32]> {
    let mut bytes = Vec::new();
    args.serialize(&mut bytes)?;
    Ok(hash(&bytes).to_bytes())
}

#[event]
pub struct BatchReviewSubmitted {
    pub review: Pubkey,
    pub manufacturer: Pubkey,
    pub batch_id: String,
    pub evidence_hash: [u8; 32],
    pub claim_hash: [u8; 32],
    pub quantity: u64,
    pub manufacture_day: i32,
    pub expiry_day: i32,
    pub product_code: String,
    pub deadline: i64,
}

#[event]
pub struct BatchReviewVote {
    pub review: Pubkey,
    pub verifier: Pubkey,
    pub approved: bool,
    pub reason: u8,
    pub approvals: u32,
    pub rejections: u32,
}

#[event]
pub struct BatchReviewWithdrawn {
    pub review: Pubkey,
    pub manufacturer: Pubkey,
}

#[derive(Accounts)]
pub struct InitializeVerifierCouncil<'info> {
    #[account(mut)]
    pub administrator: Signer<'info>,
    #[account(seeds = [AUTHORITY_CONFIG_SEED], bump = authority_config.bump,
        has_one = administrator @ Error::UnauthorizedAdministrator)]
    pub authority_config: Account<'info, AuthorityConfig>,
    #[account(init, payer = administrator, space = 8 + VerifierCouncil::INIT_SPACE,
        seeds = [COUNCIL_SEED], bump)]
    pub council: Account<'info, VerifierCouncil>,
    pub system_program: Program<'info, System>,
}

pub fn initialize_verifier_council(ctx: Context<InitializeVerifierCouncil>, members: [Pubkey; VERIFIERS]) -> Result<()> {
    for (i, member) in members.iter().enumerate() {
        require!(
            *member != Pubkey::default() && *member != ctx.accounts.administrator.key()
                && !members[..i].contains(member),
            Error::InvalidVerifier
        );
    }
    ctx.accounts.council.members = members;
    ctx.accounts.council.bump = ctx.bumps.council;
    Ok(())
}

#[derive(Accounts)]
#[instruction(args: RegisterBatchArgs)]
pub struct SubmitBatchReview<'info> {
    #[account(mut)]
    pub manufacturer: Signer<'info>,
    #[account(seeds = [ROLE_ASSIGNMENT_SEED, manufacturer.key().as_ref()], bump = role_assignment.bump,
        constraint = role_assignment.role == SupplyChainRole::Manufacturer @ Error::UnauthorizedManufacturer)]
    pub role_assignment: Account<'info, RoleAssignment>,
    #[account(seeds = [COUNCIL_SEED], bump = council.bump)]
    pub council: Account<'info, VerifierCouncil>,
    #[account(init, payer = manufacturer, space = 8 + BatchReview::INIT_SPACE,
        seeds = [REVIEW_SEED, manufacturer.key().as_ref(), args.batch_id_digest.as_ref(),
            args.document_hash.unwrap_or_default().as_ref()], bump)]
    pub review: Account<'info, BatchReview>,
    /// CHECK: The seeds bind the account and the handler checks its owner and discriminator.
    #[account(seeds = [HOLD_SEED, manufacturer.key().as_ref()], bump)]
    pub manufacturer_hold: UncheckedAccount<'info>,
    pub system_program: Program<'info, System>,
}

pub fn submit_batch_review(ctx: Context<SubmitBatchReview>, args: RegisterBatchArgs) -> Result<()> {
    require_manufacturer_clear(&ctx.accounts.manufacturer_hold.to_account_info())?;
    Batch::validate_registration(&args.batch_id, &args.product_code, args.manufacture_day, args.expiry_day, args.initial_quantity)?;
    require!(hash(args.batch_id.as_bytes()).to_bytes() == args.batch_id_digest, Error::BatchIdDigestMismatch);
    let evidence_hash = args.document_hash.filter(|value| *value != [0; 32]).ok_or(Error::VerificationEvidenceRequired)?;
    let manufacturer = ctx.accounts.manufacturer.key();
    require!(!ctx.accounts.council.members.contains(&manufacturer), Error::InvalidVerifier);
    let review = &mut ctx.accounts.review;
    review.manufacturer = manufacturer;
    review.batch_digest = args.batch_id_digest;
    review.evidence_hash = evidence_hash;
    review.claim_hash = claim_hash(&args)?;
    review.deadline = Clock::get()?.unix_timestamp.checked_add(REVIEW_SECONDS).ok_or(Error::VerificationClosed)?;
    review.bump = ctx.bumps.review;
    review.batch_id = args.batch_id.clone();
    review.product_code = args.product_code.clone();
    review.manufacture_day = args.manufacture_day;
    review.expiry_day = args.expiry_day;
    review.initial_quantity = args.initial_quantity;
    emit!(BatchReviewSubmitted {
        review: review.key(), manufacturer, batch_id: args.batch_id, evidence_hash,
        claim_hash: review.claim_hash, quantity: args.initial_quantity, manufacture_day: args.manufacture_day,
        expiry_day: args.expiry_day, product_code: args.product_code, deadline: review.deadline,
    });
    Ok(())
}

#[derive(Accounts)]
pub struct VoteBatchReview<'info> {
    pub verifier: Signer<'info>,
    #[account(seeds = [COUNCIL_SEED], bump = council.bump)]
    pub council: Account<'info, VerifierCouncil>,
    #[account(mut, seeds = [REVIEW_SEED, review.manufacturer.as_ref(), review.batch_digest.as_ref(),
        review.evidence_hash.as_ref()], bump = review.bump)]
    pub review: Account<'info, BatchReview>,
}

pub fn vote_batch_review(ctx: Context<VoteBatchReview>, approve: bool, reason: u8) -> Result<()> {
    let verifier = ctx.accounts.verifier.key();
    let member = ctx.accounts.council.member_index(verifier)?;
    let review = &mut ctx.accounts.review;
    require_keys_neq!(verifier, review.manufacturer, Error::InvalidVerifier);
    review.vote(member, approve, reason, Clock::get()?.unix_timestamp)?;
    emit!(BatchReviewVote {
        review: review.key(), verifier, approved: approve, reason,
        approvals: review.approved.count_ones(), rejections: review.rejected.count_ones(),
    });
    Ok(())
}

#[derive(Accounts)]
pub struct WithdrawBatchReview<'info> {
    pub manufacturer: Signer<'info>,
    #[account(mut, has_one = manufacturer, seeds = [REVIEW_SEED, manufacturer.key().as_ref(),
        review.batch_digest.as_ref(), review.evidence_hash.as_ref()], bump = review.bump)]
    pub review: Account<'info, BatchReview>,
}

pub fn withdraw_batch_review(ctx: Context<WithdrawBatchReview>) -> Result<()> {
    let review = &mut ctx.accounts.review;
    require!(!review.activated && !review.withdrawn && review.rejected.count_ones() < QUORUM, Error::VerificationClosed);
    review.withdrawn = true;
    emit!(BatchReviewWithdrawn { review: review.key(), manufacturer: review.manufacturer });
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    fn claim() -> RegisterBatchArgs {
        RegisterBatchArgs {
            batch_id: "LOT-1".into(), batch_id_digest: hash(b"LOT-1").to_bytes(), product_code: "PENTAVALENT".into(),
            manufacture_day: 1, expiry_day: 20, initial_quantity: 500, document_hash: Some([9; 32]),
        }
    }

    fn fresh(args: &RegisterBatchArgs) -> BatchReview {
        BatchReview {
            manufacturer: Pubkey::new_unique(), batch_digest: args.batch_id_digest, evidence_hash: [9; 32],
            claim_hash: claim_hash(args).unwrap(), deadline: 10, approved: 0, rejected: 0, rejection_reasons: [0; VERIFIERS],
            withdrawn: false, activated: false, bump: 1,
            batch_id: args.batch_id.clone(), product_code: args.product_code.clone(),
            manufacture_day: args.manufacture_day, expiry_day: args.expiry_day,
            initial_quantity: args.initial_quantity,
        }
    }

    #[test]
    fn exact_claim_requires_three_distinct_approvals() {
        let mut args = claim();
        let mut review = fresh(&args);
        review.vote(0, true, 0, 1).unwrap();
        assert!(review.vote(0, true, 0, 1).is_err());
        review.vote(1, true, 0, 1).unwrap();
        assert!(review.require_approved(&args, 1).is_err());
        review.vote(3, true, 0, 1).unwrap();
        assert!(review.require_approved(&args, 1).is_ok());
        assert!(review.require_approved(&args, 11).is_err());
        args.initial_quantity = 450;
        assert!(review.require_approved(&args, 1).is_err());
    }

    #[test]
    fn three_rejections_close_review_and_preserve_reasons() {
        let args = claim();
        let mut review = fresh(&args);
        for (member, reason) in [(0, 1), (1, 2), (4, 4)] {
            review.vote(member, false, reason, 1).unwrap();
        }
        assert_eq!(review.rejection_reasons, [1, 2, 0, 0, 4]);
        assert!(review.vote(2, true, 0, 1).is_err());
        assert!(review.require_approved(&args, 1).is_err());
    }
}
