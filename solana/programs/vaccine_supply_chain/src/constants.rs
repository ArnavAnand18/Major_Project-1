/// Static namespace that separates batch PDAs from all other account types.
pub const BATCH_SEED: &[u8] = b"vaccine_batch";
pub const AUTHORITY_CONFIG_SEED: &[u8] = b"authority_config";
pub const ROLE_ASSIGNMENT_SEED: &[u8] = b"role_assignment";
/// Namespace for one facility's on-chain quantity record for a batch.
pub const INVENTORY_SEED: &[u8] = b"inventory";
/// Namespace for immutable records of a vaccination centre opening a vial.
pub const VIAL_OPENING_SEED: &[u8] = b"vial_opening";
/// Namespace for the administrator-controlled local prototype duration rule.
pub const OPEN_VIAL_POLICY_SEED: &[u8] = b"open_vial_policy";
/// Namespace for one immutable, manually entered cold-chain observation.
pub const TEMPERATURE_CHECKPOINT_SEED: &[u8] = b"temperature_checkpoint";

/// Account format marker for safe future migrations.
/// Version 2 uses the existing reserved region for benchmark-safe activity
/// counters.  The allocated Batch account size remains unchanged.
pub const BATCH_ACCOUNT_VERSION: u8 = 2;
pub const TEMPERATURE_CHECKPOINT_ACCOUNT_VERSION: u8 = 1;
pub const INVENTORY_ACCOUNT_VERSION: u8 = 1;
pub const VIAL_OPENING_ACCOUNT_VERSION: u8 = 1;
pub const OPEN_VIAL_POLICY_ACCOUNT_VERSION: u8 = 1;
/// Technical bound only; it is not a clinical recommendation.
pub const MAX_OPEN_VIAL_USABLE_SECONDS: i64 = 31_536_000;

/// Maximum lengths keep the on-chain account fixed-size and predictable.
pub const BATCH_ID_MAX_LEN: usize = 64;
pub const PRODUCT_CODE_MAX_LEN: usize = 32;
/// Uppercase, non-identifying public checkpoint-facility label length.
pub const PUBLIC_FACILITY_CODE_MAX_LEN: usize = 32;
