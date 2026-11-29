use anchor_lang::prelude::*;

use crate::constants::{
    BATCH_ACCOUNT_VERSION, BATCH_ID_MAX_LEN, INVENTORY_ACCOUNT_VERSION,
    MAX_OPEN_VIAL_USABLE_SECONDS, OPEN_VIAL_POLICY_ACCOUNT_VERSION, PRODUCT_CODE_MAX_LEN,
    PUBLIC_FACILITY_CODE_MAX_LEN, TEMPERATURE_CHECKPOINT_ACCOUNT_VERSION,
    VIAL_OPENING_ACCOUNT_VERSION,
};

#[account]
#[derive(InitSpace)]
pub struct AuthorityConfig {
    pub administrator: Pubkey,
    pub bump: u8,
}

#[derive(AnchorSerialize, AnchorDeserialize, Clone, Copy, PartialEq, Eq, InitSpace)]
pub enum SupplyChainRole {
    Manufacturer,
    Distributor,
    VaccinationCentre,
    Administrator,
}

/// The supply-chain moment when staff made a manual temperature observation.
#[derive(AnchorSerialize, AnchorDeserialize, Clone, Copy, PartialEq, Eq, InitSpace)]
pub enum TemperatureCheckpointStage {
    ManufacturerRelease,
    DistributorReceipt,
    DistributorDispatch,
    CentreReceipt,
}

impl TemperatureCheckpointStage {
    pub fn code(self) -> u8 {
        self as u8
    }
}

/// A value that explains whether a manual reading was in the 2–8 °C range.
#[derive(AnchorSerialize, AnchorDeserialize, Clone, Copy, PartialEq, Eq, InitSpace)]
pub enum TemperatureCheckpointStatus {
    InRange,
    OutOfRange,
    NotRecorded,
}

impl TemperatureCheckpointStatus {
    pub fn code(self) -> u8 {
        self as u8
    }
}

#[account]
#[derive(InitSpace)]
pub struct RoleAssignment {
    pub actor: Pubkey,
    pub role: SupplyChainRole,
    pub bump: u8,
}

/// One immutable manufacturing lot and its current recorded custodian.
///
/// Dates use signed whole days from the Unix epoch. This compact representation
/// matches the off-chain ISO-date contract without storing a timezone or time.
/// `document_hash` is optional and must be a non-sensitive 32-byte digest.
#[account]
#[derive(InitSpace)]
pub struct Batch {
    #[max_len(BATCH_ID_MAX_LEN)]
    pub batch_id: String,
    #[max_len(PRODUCT_CODE_MAX_LEN)]
    pub product_code: String,
    pub manufacture_day: i32,
    pub expiry_day: i32,
    pub initial_quantity: u64,
    pub manufacturer: Pubkey,
    pub current_custodian: Pubkey,
    pub recall_status: bool,
    pub document_hash: Option<[u8; 32]>,
    pub bump: u8,
    pub account_version: u8,
    /// Monotonic number of lifecycle actions that changed this batch's
    /// operational state.  Benchmark workloads use it to create genuine
    /// vaccine-record write conflicts without changing the account size.
    pub activity_version: u64,
    pub temperature_checkpoint_count: u32,
    pub quantity_transfer_count: u32,
    pub vial_opening_count: u32,
    pub doses_consumed_total: u64,
    /// The first byte locks stock during an open shipment. The second remains reserved.
    pub reserved: [u8; 2],
}

impl Batch {
    /// Validate the immutable fields before a batch account is created.
    pub fn validate_registration(
        batch_id: &str,
        product_code: &str,
        manufacture_day: i32,
        expiry_day: i32,
        initial_quantity: u64,
    ) -> Result<()> {
        require!(
            !batch_id.is_empty() && batch_id.len() <= BATCH_ID_MAX_LEN,
            crate::error::VaccineSupplyChainError::InvalidBatchId
        );
        require!(
            !product_code.is_empty() && product_code.len() <= PRODUCT_CODE_MAX_LEN,
            crate::error::VaccineSupplyChainError::InvalidProductCode
        );
        require!(
            initial_quantity > 0,
            crate::error::VaccineSupplyChainError::InvalidInitialQuantity
        );
        require!(
            manufacture_day <= expiry_day,
            crate::error::VaccineSupplyChainError::InvalidDateRange
        );
        Ok(())
    }

    /// The version is set exactly once at registration.
    pub fn version() -> u8 {
        BATCH_ACCOUNT_VERSION
    }

    fn next_activity_version(&mut self) -> Result<()> {
        self.activity_version = self
            .activity_version
            .checked_add(1)
            .ok_or(crate::error::VaccineSupplyChainError::BatchActivityCounterOverflow)?;
        Ok(())
    }

    pub fn record_temperature_checkpoint(&mut self) -> Result<()> {
        self.next_activity_version()?;
        self.temperature_checkpoint_count = self
            .temperature_checkpoint_count
            .checked_add(1)
            .ok_or(crate::error::VaccineSupplyChainError::BatchActivityCounterOverflow)?;
        Ok(())
    }

    pub fn record_quantity_transfer(&mut self) -> Result<()> {
        self.next_activity_version()?;
        self.quantity_transfer_count = self
            .quantity_transfer_count
            .checked_add(1)
            .ok_or(crate::error::VaccineSupplyChainError::BatchActivityCounterOverflow)?;
        Ok(())
    }

    pub fn record_vial_opening(&mut self) -> Result<()> {
        self.next_activity_version()?;
        self.vial_opening_count = self
            .vial_opening_count
            .checked_add(1)
            .ok_or(crate::error::VaccineSupplyChainError::BatchActivityCounterOverflow)?;
        Ok(())
    }

    pub fn record_dose_consumption(&mut self, quantity: u64) -> Result<()> {
        self.next_activity_version()?;
        self.doses_consumed_total = self
            .doses_consumed_total
            .checked_add(quantity)
            .ok_or(crate::error::VaccineSupplyChainError::BatchActivityCounterOverflow)?;
        Ok(())
    }

    pub fn record_lifecycle_action(&mut self) -> Result<()> {
        self.next_activity_version()
    }
}

/// One facility's on-chain stock card for a single vaccine batch.
///
/// The registration instruction creates the manufacturer's first card with
/// `available_quantity == total_received_quantity == Batch.initial_quantity`.
/// Later instructions will move or consume quantities without modifying the
/// immutable initial Batch quantity.
#[account]
#[derive(InitSpace)]
pub struct Inventory {
    pub batch: Pubkey,
    pub facility: Pubkey,
    pub available_quantity: u64,
    pub total_received_quantity: u64,
    pub bump: u8,
    pub account_version: u8,
}

/// The immutable lifecycle state for one recorded vial-opening action.
#[derive(AnchorSerialize, AnchorDeserialize, Clone, Copy, PartialEq, Eq, InitSpace)]
pub enum VialOpeningStatus {
    Opened,
}

/// Immutable evidence that a VaccinationCentre opened stock from a batch.
///
/// The operational usable-until timestamp is recorded exactly as authorised
/// staff supplied it. A later prototype policy determines how that timestamp
/// is calculated; this account makes no medical-duration claim itself.
#[account]
#[derive(InitSpace)]
pub struct VialOpening {
    pub batch: Pubkey,
    pub centre: Pubkey,
    pub opener: Pubkey,
    pub opening_digest: [u8; 32],
    pub opened_at: i64,
    pub usable_until: i64,
    pub status: VialOpeningStatus,
    pub bump: u8,
    pub account_version: u8,
}

/// Administrator-controlled, local-prototype rule for how long an opened vial
/// remains usable. The number is configuration, never clinical guidance.
#[account]
#[derive(InitSpace)]
pub struct OpenVialPolicy {
    pub usable_seconds: i64,
    pub bump: u8,
    pub account_version: u8,
}

impl OpenVialPolicy {
    pub fn version() -> u8 {
        OPEN_VIAL_POLICY_ACCOUNT_VERSION
    }

    pub fn validate_usable_seconds(usable_seconds: i64) -> Result<()> {
        require!(
            usable_seconds > 0 && usable_seconds <= MAX_OPEN_VIAL_USABLE_SECONDS,
            crate::error::VaccineSupplyChainError::InvalidOpenVialPolicyDuration
        );
        Ok(())
    }
}

impl VialOpening {
    pub fn version() -> u8 {
        VIAL_OPENING_ACCOUNT_VERSION
    }

    pub fn validate_window(opened_at: i64, usable_until: i64) -> Result<()> {
        require!(
            usable_until > opened_at,
            crate::error::VaccineSupplyChainError::InvalidVialOpeningWindow
        );
        Ok(())
    }
}

impl Inventory {
    pub fn version() -> u8 {
        INVENTORY_ACCOUNT_VERSION
    }

    pub fn validate_initial_quantity(quantity: u64) -> Result<()> {
        require!(
            quantity > 0,
            crate::error::VaccineSupplyChainError::InvalidInitialQuantity
        );
        Ok(())
    }
}

/// Immutable on-chain evidence of one staff-entered checkpoint.
///
/// Temperature is stored as tenths of a degree Celsius: `52` means `5.2 °C`.
/// A new PDA is created for every unique observation; this account has no
/// update instruction, so a later custody transfer cannot overwrite it.
#[account]
#[derive(InitSpace)]
pub struct TemperatureCheckpoint {
    pub batch: Pubkey,
    pub recorded_by: Pubkey,
    pub stage: TemperatureCheckpointStage,
    #[max_len(PUBLIC_FACILITY_CODE_MAX_LEN)]
    pub public_facility_code: String,
    pub captured_at: i64,
    pub temperature_tenths: Option<i16>,
    pub status: TemperatureCheckpointStatus,
    pub evidence_hash: Option<[u8; 32]>,
    pub bump: u8,
    pub account_version: u8,
}

impl TemperatureCheckpoint {
    pub fn version() -> u8 {
        TEMPERATURE_CHECKPOINT_ACCOUNT_VERSION
    }
}

#[cfg(test)]
mod tests {
    use anchor_lang::prelude::Pubkey;

    use super::{Batch, Inventory, OpenVialPolicy, VialOpening};

    #[test]
    fn accepts_valid_registration_fields() {
        assert!(
            Batch::validate_registration("PENTA-SIM-001", "PENTAVALENT", 20_000, 20_730, 500)
                .is_ok()
        );
    }

    #[test]
    fn rejects_empty_batch_id() {
        assert!(Batch::validate_registration("", "PENTAVALENT", 20_000, 20_730, 500).is_err());
    }

    #[test]
    fn rejects_zero_quantity_and_reversed_dates() {
        assert!(
            Batch::validate_registration("PENTA-SIM-001", "PENTAVALENT", 20_000, 20_730, 0)
                .is_err()
        );
        assert!(
            Batch::validate_registration("PENTA-SIM-001", "PENTAVALENT", 20_731, 20_730, 500)
                .is_err()
        );
    }

    #[test]
    fn inventory_rejects_zero_initial_quantity() {
        assert!(Inventory::validate_initial_quantity(0).is_err());
        assert!(Inventory::validate_initial_quantity(500).is_ok());
    }

    #[test]
    fn vial_opening_requires_a_future_usable_until_time() {
        assert!(VialOpening::validate_window(1_000, 1_001).is_ok());
        assert!(VialOpening::validate_window(1_000, 1_000).is_err());
        assert!(VialOpening::validate_window(1_000, 999).is_err());
    }

    #[test]
    fn open_vial_policy_requires_a_positive_bounded_duration() {
        assert!(OpenVialPolicy::validate_usable_seconds(3_600).is_ok());
        assert!(OpenVialPolicy::validate_usable_seconds(0).is_err());
        assert!(OpenVialPolicy::validate_usable_seconds(31_536_001).is_err());
    }

    #[test]
    fn batch_activity_counters_are_independent_and_monotonic() {
        let mut batch = Batch {
            batch_id: "PENTA-BENCH-001".to_string(),
            product_code: "PENTAVALENT".to_string(),
            manufacture_day: 20_000,
            expiry_day: 20_730,
            initial_quantity: 500,
            manufacturer: Pubkey::default(),
            current_custodian: Pubkey::default(),
            recall_status: false,
            document_hash: None,
            bump: 0,
            account_version: Batch::version(),
            activity_version: 0,
            temperature_checkpoint_count: 0,
            quantity_transfer_count: 0,
            vial_opening_count: 0,
            doses_consumed_total: 0,
            reserved: [0; 2],
        };

        batch.record_temperature_checkpoint().unwrap();
        batch.record_quantity_transfer().unwrap();
        batch.record_vial_opening().unwrap();
        batch.record_dose_consumption(3).unwrap();
        batch.record_lifecycle_action().unwrap();

        assert_eq!(batch.activity_version, 5);
        assert_eq!(batch.temperature_checkpoint_count, 1);
        assert_eq!(batch.quantity_transfer_count, 1);
        assert_eq!(batch.vial_opening_count, 1);
        assert_eq!(batch.doses_consumed_total, 3);
    }
}
