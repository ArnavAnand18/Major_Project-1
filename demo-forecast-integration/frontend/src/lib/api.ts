export type ActionName = "dispatch_shipment" | "record_shipment_receipt" | "vote_shipment_dispute" | "submit_batch_review" | "vote_batch_review" | "withdraw_batch_review" | "register_batch" | "transfer_custody" | "transfer_quantity" | "set_recall" | "record_temperature_checkpoint" | "record_vial_opening" | "consume_doses";

export type ChainActionPlan = {
  request_id: string;
  action: ActionName;
  status: "pending_signature";
  cluster: "localnet";
  program_id: string;
  expected_signer_wallet: string;
  requires_wallet_signature: true;
  instruction: string;
  accounts: Record<string, string>;
  args: Record<string, unknown>;
  next_step: string;
};

export type LocalDemoActor = { actor_id: string; wallet_address: string; role: string };

export type RegistrationPayload = {
  batch_id: string;
  product_code: string;
  manufacture_date: string;
  expiry_date: string;
  initial_quantity: number;
  document_hash?: string;
};

export type PublicBatchVerification = {
  batch_id: string;
  product_code: string;
  expiry_date: string;
  expiry_status: "valid" | "expired";
  recall_status: boolean;
  custody_history_recorded: boolean;
};

export type CentreBalanceObservation = {
  event: "quantity_transferred" | "doses_consumed";
  available_quantity_after: number;
  quantity_changed: number;
  direction: "inbound" | "outbound" | "consumed";
  observed_at: string;
  transaction_signature: string;
  chain_slot: number;
};

export type CentreVialOpening = {
  vial_opening_address: string;
  opened_at: string;
  usable_until: string;
  status: "opened";
  transaction_signature: string;
  chain_slot: number;
};

export type CentreDoseConsumption = {
  vial_opening_address: string;
  quantity: number;
  available_quantity_after: number;
  consumed_at: string;
  transaction_signature: string;
  chain_slot: number;
};

export type CentreActivity = {
  batch_id: string;
  centre_actor_id: string;
  centre_wallet_address: string;
  latest_indexed_available_quantity: number | null;
  latest_indexed_slot: number | null;
  balance_observations: CentreBalanceObservation[];
  vial_openings: CentreVialOpening[];
  dose_consumptions: CentreDoseConsumption[];
  projection_notice: string;
};

type ApiError = {
  detail?: { error?: { message?: string } };
};

export type OnChainAiStatus = {
  sync: "waiting" | "ready" | "retrying";
  last_checked: string | null;
  finalized_slot: number | null;
  consumption_events: number;
  transfer_events: number;
  forecast_series_ready: number;
  anomaly_model_version: string | null;
  anomaly_training_rows: number;
};

export async function getOnChainAiStatus(signal: AbortSignal): Promise<OnChainAiStatus> {
  const response = await fetch("/api/v1/ai/on-chain-status", { signal });
  if (!response.ok) throw new Error("Could not read the training status.");
  return (await response.json()) as OnChainAiStatus;
}

type TrainingSource = "solana_finalized" | "synthetic_demo";

export type TransferAnomalyReview = {
  batch_id: string;
  model_version: string;
  training_source: TrainingSource;
  training_rows: number;
  dataset_rows: number;
  history_limit: number;
  inspected_signatures: number;
  unavailable_transactions: number;
  transfers: {
    signature: string;
    event_index: number;
    block_time: string;
    source: string;
    destination: string;
    quantity: string;
    expiry_days_at_transfer: number;
    score: number;
    review_priority: "low" | "medium" | "high";
  }[];
};

export async function getTransferAnomalies(actorId: string, batchId: string, signal: AbortSignal): Promise<TransferAnomalyReview> {
  const response = await fetch(`/api/v1/batches/${encodeURIComponent(batchId)}/transfer-anomalies`, {
    headers: { "X-Actor-ID": actorId },
    signal
  });
  if (!response.ok) {
    const problem = (await response.json().catch(() => ({}))) as ApiError;
    throw new Error(problem.detail?.error?.message ?? `The API returned HTTP ${response.status}.`);
  }
  return (await response.json()) as TransferAnomalyReview;
}

async function post<T>(path: string, actorId: string, body?: unknown, signal?: AbortSignal): Promise<T> {
  const response = await fetch(`/api/v1${path}`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "X-Actor-ID": actorId
    },
    body: body === undefined ? undefined : JSON.stringify(body),
    signal
  });
  if (!response.ok) {
    const problem = (await response.json().catch(() => ({}))) as ApiError;
    throw new Error(problem.detail?.error?.message ?? `The API returned HTTP ${response.status}.`);
  }
  return (await response.json()) as T;
}

const requestPlan = post<ChainActionPlan>;

export type ForecastPreview = {
  forecast_start: string;
  expiry: string;
  model_version: string;
  training_source: TrainingSource;
  source_profile: string | null;
  destination_profile: string;
  source_stock: number;
  destination_stock: number;
  source_forecast: number | null;
  destination_forecast: number;
  quantity: number;
};

export function requestForecastTransfer(actorId: string, batchId: string, destinationId: string, signal: AbortSignal, reviewed?: ForecastPreview) {
  return post<{ preview: ForecastPreview; plan?: ChainActionPlan }>(
    `/batches/${encodeURIComponent(batchId)}/forecast-transfer`, actorId,
    { destination_actor_id: destinationId, reviewed }, signal
  );
}

export async function getLocalDemoActor(walletAddress: string): Promise<LocalDemoActor> {
  const response = await fetch(`/api/v1/local-demo/actors/${encodeURIComponent(walletAddress)}`);
  if (!response.ok) {
    const problem = (await response.json().catch(() => ({}))) as ApiError;
    throw new Error(problem.detail?.error?.message ?? `The API returned HTTP ${response.status}.`);
  }
  return (await response.json()) as LocalDemoActor;
}

export function requestRegistrationPlan(actorId: string, payload: RegistrationPayload): Promise<ChainActionPlan> {
  return requestPlan("/chain-actions/register-batch", actorId, payload);
}

export function requestTransferPlan(
  actorId: string,
  batchId: string,
  destinationActorId: string
): Promise<ChainActionPlan> {
  return requestPlan(`/batches/${encodeURIComponent(batchId)}/chain-actions/transfer`, actorId, {
    destination_actor_id: destinationActorId
  });
}

/** Prepare only; Solana checks the source's current on-chain balance on execution. */
export function requestQuantityTransferPlan(
  actorId: string,
  batchId: string,
  destinationActorId: string,
  quantity: number
): Promise<ChainActionPlan> {
  return requestPlan(`/batches/${encodeURIComponent(batchId)}/chain-actions/transfer-quantity`, actorId, {
    destination_actor_id: destinationActorId,
    quantity
  });
}

export function requestRecallPlan(actorId: string, batchId: string): Promise<ChainActionPlan> {
  return requestPlan(`/batches/${encodeURIComponent(batchId)}/chain-actions/recall`, actorId);
}

export type TemperatureCheckpointPayload = {
  stage: "manufacturer_release" | "distributor_receipt" | "distributor_dispatch" | "centre_receipt";
  public_facility_code: string;
  captured_at: string;
  temperature_c?: number;
  status: "in_range" | "out_of_range" | "not_recorded";
  evidence_hash?: string;
};

/** Prepare only. Wallet signing/submission remains a separate user-approved step. */
export function requestTemperatureCheckpointPlan(
  actorId: string,
  batchId: string,
  payload: TemperatureCheckpointPayload
): Promise<ChainActionPlan> {
  return requestPlan(`/batches/${encodeURIComponent(batchId)}/chain-actions/temperature-checkpoint`, actorId, payload);
}

export function requestVialOpeningPlan(actorId: string, batchId: string): Promise<ChainActionPlan> {
  return requestPlan(`/batches/${encodeURIComponent(batchId)}/chain-actions/vial-opening`, actorId);
}

export function requestDoseConsumptionPlan(actorId: string, batchId: string, vialOpeningAddress: string, quantity: number): Promise<ChainActionPlan> {
  return requestPlan(`/batches/${encodeURIComponent(batchId)}/chain-actions/consume-doses`, actorId, {
    vial_opening_address: vialOpeningAddress,
    quantity
  });
}

export async function getPublicBatchVerification(batchId: string): Promise<PublicBatchVerification> {
  const response = await fetch(`/api/v1/public/batches/${encodeURIComponent(batchId)}`);
  if (!response.ok) {
    const problem = (await response.json().catch(() => ({}))) as ApiError;
    throw new Error(problem.detail?.error?.message ?? `The API returned HTTP ${response.status}.`);
  }
  return (await response.json()) as PublicBatchVerification;
}

export async function getCentreActivity(actorId: string, batchId: string): Promise<CentreActivity> {
  const response = await fetch(`/api/v1/batches/${encodeURIComponent(batchId)}/centre-activity`, {
    headers: { "X-Actor-ID": actorId }
  });
  if (!response.ok) {
    const problem = (await response.json().catch(() => ({}))) as ApiError;
    throw new Error(problem.detail?.error?.message ?? `The API returned HTTP ${response.status}.`);
  }
  return (await response.json()) as CentreActivity;
}
