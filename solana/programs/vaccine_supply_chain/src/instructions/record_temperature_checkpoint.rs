use anchor_lang::prelude::*;
use solana_sha256_hasher::hash;

use crate::{
    constants::*,
    error::VaccineSupplyChainError,
    state::{
        Batch, RoleAssignment, SupplyChainRole, TemperatureCheckpoint, TemperatureCheckpointStage,
        TemperatureCheckpointStatus,
    },
};

#[event]
pub struct TemperatureCheckpointRecorded {
    pub checkpoint: Pubkey,
    pub batch: Pubkey,
    pub recorded_by: Pubkey,
    pub stage: TemperatureCheckpointStage,
    pub public_facility_code: String,
    pub captured_at: i64,
    pub temperature_tenths: Option<i16>,
    pub status: TemperatureCheckpointStatus,
    pub evidence_hash: Option<[u8; 32]>,
}

#[derive(Accounts)]
#[instruction(checkpoint_digest: [u8; 32])]
pub struct RecordTemperatureCheckpoint<'info> {
    #[account(mut, has_one = current_custodian @ VaccineSupplyChainError::UnauthorizedCustodyTransfer)]
    pub batch: Account<'info, Batch>,
    pub current_custodian: Signer<'info>,
    #[account(
        seeds = [ROLE_ASSIGNMENT_SEED, current_custodian.key().as_ref()],
        bump = current_role.bump,
        constraint = matches!(current_role.role, SupplyChainRole::Manufacturer | SupplyChainRole::Distributor | SupplyChainRole::VaccinationCentre)
            @ VaccineSupplyChainError::UnauthorizedCustodyTransfer
    )]
    pub current_role: Account<'info, RoleAssignment>,
    #[account(mut)]
    pub payer: Signer<'info>,
    #[account(
        init,
        payer = payer,
        space = 8 + TemperatureCheckpoint::INIT_SPACE,
        seeds = [TEMPERATURE_CHECKPOINT_SEED, checkpoint_digest.as_ref()],
        bump
    )]
    pub checkpoint: Account<'info, TemperatureCheckpoint>,
    pub system_program: Program<'info, System>,
}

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
    require!(
        !ctx.accounts.batch.recall_status,
        VaccineSupplyChainError::BatchAlreadyRecalled
    );
    validate_temperature(temperature_tenths, status)?;
    validate_public_facility_code(&public_facility_code)?;
    require!(
        checkpoint_digest
            == checkpoint_digest_for(
                ctx.accounts.batch.key(),
                ctx.accounts.current_custodian.key(),
                stage,
                &public_facility_code,
                captured_at,
                temperature_tenths,
                status,
                evidence_hash,
            ),
        VaccineSupplyChainError::CheckpointDigestMismatch
    );

    let checkpoint = &mut ctx.accounts.checkpoint;
    checkpoint.batch = ctx.accounts.batch.key();
    checkpoint.recorded_by = ctx.accounts.current_custodian.key();
    checkpoint.stage = stage;
    checkpoint.public_facility_code = public_facility_code;
    checkpoint.captured_at = captured_at;
    checkpoint.temperature_tenths = temperature_tenths;
    checkpoint.status = status;
    checkpoint.evidence_hash = evidence_hash;
    checkpoint.bump = ctx.bumps.checkpoint;
    checkpoint.account_version = TemperatureCheckpoint::version();
    ctx.accounts.batch.record_temperature_checkpoint()?;

    emit!(TemperatureCheckpointRecorded {
        checkpoint: checkpoint.key(),
        batch: checkpoint.batch,
        recorded_by: checkpoint.recorded_by,
        stage: checkpoint.stage,
        public_facility_code: checkpoint.public_facility_code.clone(),
        captured_at: checkpoint.captured_at,
        temperature_tenths: checkpoint.temperature_tenths,
        status: checkpoint.status,
        evidence_hash: checkpoint.evidence_hash,
    });
    Ok(())
}

fn validate_public_facility_code(value: &str) -> Result<()> {
    let valid = (2..=PUBLIC_FACILITY_CODE_MAX_LEN).contains(&value.len())
        && value.bytes().all(|byte| {
            byte.is_ascii_uppercase() || byte.is_ascii_digit() || byte == b'_' || byte == b'-'
        });
    require!(valid, VaccineSupplyChainError::InvalidPublicFacilityCode);
    Ok(())
}

fn validate_temperature(
    temperature_tenths: Option<i16>,
    status: TemperatureCheckpointStatus,
) -> Result<()> {
    let is_in_range = |value: i16| (20..=80).contains(&value);
    let valid = match (temperature_tenths, status) {
        (Some(value), TemperatureCheckpointStatus::InRange) => is_in_range(value),
        (Some(value), TemperatureCheckpointStatus::OutOfRange) => !is_in_range(value),
        (None, TemperatureCheckpointStatus::NotRecorded) => true,
        _ => false,
    };
    require!(valid, VaccineSupplyChainError::InvalidCheckpointTemperature);
    Ok(())
}

fn checkpoint_digest_for(
    batch: Pubkey,
    recorded_by: Pubkey,
    stage: TemperatureCheckpointStage,
    public_facility_code: &str,
    captured_at: i64,
    temperature_tenths: Option<i16>,
    status: TemperatureCheckpointStatus,
    evidence_hash: Option<[u8; 32]>,
) -> [u8; 32] {
    let mut preimage = Vec::with_capacity(112);
    preimage.extend_from_slice(batch.as_ref());
    preimage.extend_from_slice(recorded_by.as_ref());
    preimage.push(stage.code());
    preimage.extend_from_slice(&(public_facility_code.len() as u32).to_le_bytes());
    preimage.extend_from_slice(public_facility_code.as_bytes());
    preimage.extend_from_slice(&captured_at.to_le_bytes());
    match temperature_tenths {
        Some(value) => {
            preimage.push(1);
            preimage.extend_from_slice(&value.to_le_bytes());
        }
        None => preimage.push(0),
    }
    preimage.push(status.code());
    match evidence_hash {
        Some(value) => {
            preimage.push(1);
            preimage.extend_from_slice(&value);
        }
        None => preimage.push(0),
    }
    hash(&preimage).to_bytes()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn temperature_status_must_match_the_two_to_eight_degree_rule() {
        assert!(validate_temperature(Some(52), TemperatureCheckpointStatus::InRange).is_ok());
        assert!(validate_temperature(Some(89), TemperatureCheckpointStatus::OutOfRange).is_ok());
        assert!(validate_temperature(Some(89), TemperatureCheckpointStatus::InRange).is_err());
        assert!(validate_temperature(None, TemperatureCheckpointStatus::NotRecorded).is_ok());
        assert!(validate_temperature(None, TemperatureCheckpointStatus::OutOfRange).is_err());
    }

    #[test]
    fn public_facility_code_is_short_and_non_identifying() {
        assert!(validate_public_facility_code("NCR-DIST-A").is_ok());
        assert!(validate_public_facility_code("ncr-dist-a").is_err());
        assert!(validate_public_facility_code("NCR DIST A").is_err());
    }
}
