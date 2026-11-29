//! Local-only Anchor program for Pentavalent vaccine batch traceability.
//!
//! This first increment defines the Batch account. Instructions are added one
//! at a time after their role constraints and failure tests are specified.

pub mod constants;
pub mod error;
pub mod instructions;
pub mod state;

use anchor_lang::prelude::*;
use instructions::*;
use state::{SupplyChainRole, TemperatureCheckpointStage, TemperatureCheckpointStatus};

declare_id!("489pznKdyZt6Z4C2tHy8GNrPmzYipAUnPSzTtGgV5NAv");

#[program]
pub mod vaccine_supply_chain {
    use super::*;
    pub fn initialize_authority(ctx: Context<InitializeAuthority>) -> Result<()> { instructions::initialize_authority(ctx) }
    pub fn grant_role(ctx: Context<GrantRole>, actor: Pubkey, role: SupplyChainRole) -> Result<()> { instructions::grant_role(ctx, actor, role) }
    pub fn initialize_verifier_council(ctx: Context<InitializeVerifierCouncil>, members: [Pubkey; 5]) -> Result<()> {
        instructions::initialize_verifier_council(ctx, members)
    }
    pub fn submit_batch_review(ctx: Context<SubmitBatchReview>, args: RegisterBatchArgs) -> Result<()> {
        instructions::submit_batch_review(ctx, args)
    }
    pub fn vote_batch_review(ctx: Context<VoteBatchReview>, approve: bool, reason: u8) -> Result<()> {
        instructions::vote_batch_review(ctx, approve, reason)
    }
    pub fn withdraw_batch_review(ctx: Context<WithdrawBatchReview>) -> Result<()> {
        instructions::withdraw_batch_review(ctx)
    }
    pub fn register_batch(ctx: Context<RegisterBatch>, args: RegisterBatchArgs) -> Result<()> { instructions::register_batch(ctx, args) }
    pub fn dispatch_shipment(ctx: Context<DispatchShipment>, expected_quantity: u64, evidence_hash: [u8; 32]) -> Result<()> {
        instructions::dispatch_shipment(ctx, expected_quantity, evidence_hash)
    }
    pub fn record_shipment_receipt(
        ctx: Context<RecordShipmentReceipt>, received_quantity: u64, evidence_hash: [u8; 32], reports_match: bool,
    ) -> Result<()> {
        instructions::record_shipment_receipt(ctx, received_quantity, evidence_hash, reports_match)
    }
    pub fn vote_shipment_dispute(ctx: Context<VoteShipmentDispute>, approve_release: bool) -> Result<()> {
        instructions::vote_shipment_dispute(ctx, approve_release)
    }
    pub fn transfer_custody(ctx: Context<TransferCustody>) -> Result<()> { instructions::transfer_custody(ctx) }
    pub fn transfer_quantity(ctx: Context<TransferQuantity>, quantity: u64) -> Result<()> {
        instructions::transfer_quantity(ctx, quantity)
    }
    pub fn record_vial_opening(
        ctx: Context<RecordVialOpening>,
        opening_nonce: [u8; 32],
    ) -> Result<()> {
        instructions::record_vial_opening(ctx, opening_nonce)
    }
    pub fn initialize_open_vial_policy(
        ctx: Context<InitializeOpenVialPolicy>,
        usable_seconds: i64,
    ) -> Result<()> {
        instructions::initialize_open_vial_policy(ctx, usable_seconds)
    }
    pub fn set_open_vial_policy(ctx: Context<SetOpenVialPolicy>, usable_seconds: i64) -> Result<()> {
        instructions::set_open_vial_policy(ctx, usable_seconds)
    }
    pub fn consume_doses(ctx: Context<ConsumeDoses>, quantity: u64) -> Result<()> {
        instructions::consume_doses(ctx, quantity)
    }
    pub fn set_recall(ctx: Context<SetRecall>) -> Result<()> { instructions::set_recall(ctx) }
    pub fn record_temperature_checkpoint(
        ctx: Context<RecordTemperatureCheckpoint>,
        checkpoint_digest: [u8; 32],
        stage: TemperatureCheckpointStage,
        public_facility_code: String,
        captured_at: i64,
        temperature_tenths: Option<i16>,
        status: TemperatureCheckpointStatus,
        evidence_hash: Option<[u8; 32]>,
    ) -> Result<()> {
        instructions::record_temperature_checkpoint(
            ctx, checkpoint_digest, stage, public_facility_code, captured_at, temperature_tenths, status, evidence_hash,
        )
    }
}
