use anchor_lang::prelude::*;

#[error_code]
pub enum VaccineSupplyChainError {
    #[msg("The batch ID is empty or exceeds the supported length")]
    InvalidBatchId,
    #[msg("The product code is empty or exceeds the supported length")]
    InvalidProductCode,
    #[msg("The initial quantity must be greater than zero")]
    InvalidInitialQuantity,
    #[msg("The manufacture date cannot be after the expiry date")]
    InvalidDateRange,
    #[msg("Only an authorised manufacturer may register a batch")]
    UnauthorizedManufacturer,
    #[msg("Only the configured administrator may assign roles")]
    UnauthorizedAdministrator,
    #[msg("The supplied batch ID digest does not match the batch ID")]
    BatchIdDigestMismatch,
    #[msg("Only the current custodian may transfer custody")]
    UnauthorizedCustodyTransfer,
    #[msg("The destination must be a different authorised supply-chain actor")]
    InvalidTransferDestination,
    #[msg("Only the manufacturer or administrator may recall a batch")]
    UnauthorizedRecall,
    #[msg("A batch is already recalled")]
    BatchAlreadyRecalled,
    #[msg("The supplied checkpoint digest does not match the checkpoint data")]
    CheckpointDigestMismatch,
    #[msg("The checkpoint temperature and status are inconsistent")]
    InvalidCheckpointTemperature,
    #[msg("The transfer quantity must be greater than zero")]
    InvalidTransferQuantity,
    #[msg("The source inventory has insufficient available quantity")]
    InsufficientInventory,
    #[msg("The supplied inventory does not belong to this batch and facility")]
    InvalidInventoryAccount,
    #[msg("The resulting inventory balance is outside the supported range")]
    InventoryArithmeticOverflow,
    #[msg("A recalled batch cannot have quantity transferred")]
    RecalledBatchTransfer,
    #[msg("Only an authorised vaccination centre may record a vial opening")]
    UnauthorizedVialOpening,
    #[msg("A vial can only be opened when the centre has available on-chain inventory")]
    NoAvailableInventory,
    #[msg("The vial opening usable-until time must be after its opened time")]
    InvalidVialOpeningWindow,
    #[msg("The supplied vial opening digest does not match the opening data")]
    VialOpeningDigestMismatch,
    #[msg("A recalled batch cannot have a vial opening recorded")]
    RecalledBatchVialOpening,
    #[msg("Only an authorised vaccination centre may consume doses")]
    UnauthorizedDoseConsumption,
    #[msg("A batch that is past its expiry day cannot have doses consumed")]
    ExpiredBatchConsumption,
    #[msg("The selected vial opening is past its usable-until time")]
    ExpiredVialOpening,
    #[msg("The open-vial policy duration must be positive and within the prototype limit")]
    InvalidOpenVialPolicyDuration,
    #[msg("Only the configured administrator may manage the open-vial policy")]
    UnauthorizedOpenVialPolicy,
    #[msg("The configured open-vial duration cannot be added safely to the opening time")]
    OpenVialPolicyTimeOverflow,
    #[msg(
        "The public facility code must be 2–32 uppercase letters, digits, underscores, or hyphens"
    )]
    InvalidPublicFacilityCode,
    #[msg("The batch activity counter cannot be incremented safely")]
    BatchActivityCounterOverflow,
    #[msg("The council needs distinct independent verifier keys, and only its members may vote")]
    InvalidVerifier,
    #[msg("Attach a nonzero evidence digest to submit this batch for independent review")]
    VerificationEvidenceRequired,
    #[msg("This review is closed or its approval has expired")]
    VerificationClosed,
    #[msg("This verifier already voted on this submission")]
    DuplicateVerificationVote,
    #[msg("Select a supported rejection reason")]
    InvalidVerificationReason,
    #[msg("Three independent approvals are required to activate the batch")]
    BatchApprovalRequired,
    #[msg("The registration differs from the claim reviewed by the verifiers")]
    VerificationClaimMismatch,
    #[msg("Dispatch from a manufacturer requires a signed distributor receipt")]
    ShipmentRequired,
    #[msg("Stock transfers are paused while the shipment awaits receipt or review")]
    ShipmentLocked,
    #[msg("This shipment does not accept this action in its current state")]
    ShipmentStateMismatch,
    #[msg("This manufacturer has an unresolved shipment dispute")]
    ManufacturerOnHold,
    #[msg("The manufacturer hold account is invalid")]
    InvalidManufacturerHold,
    #[msg("The dispatch quantity must equal the manufacturer's current available stock")]
    ShipmentQuantityChanged,
    #[msg("Only the distributor named at dispatch may sign this receipt")]
    ShipmentWrongDistributor,
}
