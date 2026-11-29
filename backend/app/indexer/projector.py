"""Transactionally project validated confirmed events into operational tables."""

from datetime import UTC, date, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.chain.models import BatchSnapshot, ConfirmedChainEvent
from app.models.entities import Actor, Batch, ChainIndexerCursor, CustodyTransfer, IndexedChainEvent, OperationalCheckpoint
from app.models.enums import CheckpointStage, CheckpointStatus


class ProjectionError(ValueError):
    """A confirmed chain event cannot safely be reconciled with local identities/state."""


class ChainProjector:
    """Apply exactly one event within the caller's database transaction."""

    def apply(self, session: Session, confirmed: ConfirmedChainEvent, snapshot: BatchSnapshot) -> bool:
        """Return false for a replay; otherwise atomically project one valid event."""

        if confirmed.event.batch_pda_address != snapshot.pda_address:
            raise ProjectionError("Event batch PDA does not match the validated account snapshot.")
        existing_event = session.scalar(
            select(IndexedChainEvent).where(
                IndexedChainEvent.transaction_signature == confirmed.transaction_signature,
                IndexedChainEvent.event_index == confirmed.event_index,
            )
        )
        if existing_event is not None:
            return False
        if confirmed.event.name == "BatchRegistered":
            self._register_batch(session, confirmed, snapshot)
        elif confirmed.event.name == "CustodyTransferred":
            self._transfer_custody(session, confirmed, snapshot)
        elif confirmed.event.name == "QuantityTransferred":
            self._transfer_quantity(session, confirmed, snapshot)
        elif confirmed.event.name == "BatchRecalled":
            self._recall_batch(session, confirmed, snapshot)
        elif confirmed.event.name == "TemperatureCheckpointRecorded":
            self._record_temperature_checkpoint(session, confirmed, snapshot)
        elif confirmed.event.name == "VialOpeningRecorded":
            self._record_vial_opening(session, confirmed, snapshot)
        elif confirmed.event.name == "DosesConsumed":
            self._record_dose_consumption(session, confirmed, snapshot)
        else:
            raise ProjectionError(f"Unsupported Anchor event: {confirmed.event.name}")
        session.add(
            IndexedChainEvent(
                transaction_signature=confirmed.transaction_signature,
                event_index=confirmed.event_index,
                chain_slot=confirmed.chain_slot,
                event_name=confirmed.event.name,
                batch_pda_address=confirmed.event.batch_pda_address,
                observed_at=confirmed.observed_at,
                raw_event={"payload": confirmed.event.payload},
            )
        )
        session.flush()
        return True

    def _record_vial_opening(self, session: Session, confirmed: ConfirmedChainEvent, snapshot: BatchSnapshot) -> None:
        batch = session.scalar(select(Batch).where(Batch.pda_address == snapshot.pda_address))
        if batch is None:
            raise ProjectionError("Cannot project vial opening before the batch registration is indexed.")
        payload = confirmed.event.payload
        centre = self._actor_for_wallet(session, str(payload["centre"]))
        if centre.role.value != "vaccination_centre" or payload.get("opener") != centre.wallet_address:
            raise ProjectionError("Vial-opening event is not mapped to an authorised vaccination centre.")
        opened_at = payload.get("opened_at")
        usable_until = payload.get("usable_until")
        opening_status = payload.get("status")
        if (
            not isinstance(opened_at, int)
            or not isinstance(usable_until, int)
            or usable_until <= opened_at
            or opening_status != 0
        ):
            raise ProjectionError("Vial-opening event contains an invalid lifecycle window.")

    def _record_dose_consumption(self, session: Session, confirmed: ConfirmedChainEvent, snapshot: BatchSnapshot) -> None:
        batch = session.scalar(select(Batch).where(Batch.pda_address == snapshot.pda_address))
        if batch is None:
            raise ProjectionError("Cannot project dose consumption before the batch registration is indexed.")
        payload = confirmed.event.payload
        centre = self._actor_for_wallet(session, str(payload["centre"]))
        quantity = payload.get("quantity")
        available_after = payload.get("available_quantity_after")
        consumed_at = payload.get("consumed_at")
        if centre.role.value != "vaccination_centre":
            raise ProjectionError("Dose-consumption event is not mapped to a vaccination centre.")
        if (
            not isinstance(quantity, int)
            or quantity <= 0
            or not isinstance(available_after, int)
            or available_after < 0
            or not isinstance(consumed_at, int)
        ):
            raise ProjectionError("Dose-consumption event contains invalid quantities or time.")
        opening_events = session.scalars(
            select(IndexedChainEvent).where(
                IndexedChainEvent.batch_pda_address == snapshot.pda_address,
                IndexedChainEvent.event_name == "VialOpeningRecorded",
            )
        ).all()
        matching_opening = next(
            (
                event.raw_event.get("payload", {})
                for event in opening_events
                if event.raw_event.get("payload", {}).get("vial_opening") == payload.get("vial_opening")
            ),
            None,
        )
        if matching_opening is None or matching_opening.get("centre") != centre.wallet_address:
            raise ProjectionError("Dose consumption does not match an indexed vial opening at this centre.")
        if not matching_opening["opened_at"] <= consumed_at <= matching_opening["usable_until"]:
            raise ProjectionError("Dose consumption falls outside the vial's usable time window.")

    def update_cursor(self, session: Session, program_id: str, signature: str, slot: int) -> None:
        cursor = session.get(ChainIndexerCursor, program_id)
        if cursor is None:
            cursor = ChainIndexerCursor(program_id=program_id)
            session.add(cursor)
        cursor.last_signature = signature
        cursor.last_slot = slot

    @staticmethod
    def _actor_for_wallet(session: Session, wallet_address: str) -> Actor:
        actor = session.scalar(select(Actor).where(Actor.wallet_address == wallet_address))
        if actor is None or not actor.is_active:
            raise ProjectionError("The chain wallet is not an active mapped local actor.")
        return actor

    def _register_batch(self, session: Session, confirmed: ConfirmedChainEvent, snapshot: BatchSnapshot) -> None:
        event_manufacturer = confirmed.event.payload.get("manufacturer")
        if event_manufacturer != snapshot.manufacturer:
            raise ProjectionError("Registration event manufacturer differs from Batch account state.")
        if (
            confirmed.event.payload.get("batch_id") != snapshot.batch_id
            or confirmed.event.payload.get("product_code") != snapshot.product_code
            or confirmed.event.payload.get("initial_quantity") != snapshot.initial_quantity
            or confirmed.event.payload.get("manufacture_day") != (snapshot.manufacture_date - date(1970, 1, 1)).days
            or confirmed.event.payload.get("expiry_day") != (snapshot.expiry_date - date(1970, 1, 1)).days
        ):
            raise ProjectionError("Registration event immutable fields differ from Batch account state.")
        manufacturer = self._actor_for_wallet(session, snapshot.manufacturer)
        existing = session.scalar(select(Batch).where(Batch.batch_id == snapshot.batch_id))
        if existing is not None:
            if existing.pda_address != snapshot.pda_address:
                raise ProjectionError("Batch ID already belongs to a different PDA.")
            # Older projections predate this field.  A safe replay can fill it
            # from the already validated on-chain account without changing
            # immutable batch evidence.
            if existing.manufacturer_wallet_address is None:
                existing.manufacturer_wallet_address = snapshot.manufacturer
            return
        session.add(
            Batch(
                batch_id=snapshot.batch_id,
                pda_address=snapshot.pda_address,
                product_code=snapshot.product_code,
                manufacture_date=snapshot.manufacture_date,
                expiry_date=snapshot.expiry_date,
                initial_quantity=snapshot.initial_quantity,
                manufacturer_wallet_address=snapshot.manufacturer,
                current_custodian_actor_id=manufacturer.id,
                recall_status=False,
                document_hash=snapshot.document_hash,
                registration_signature=confirmed.transaction_signature,
                registration_slot=confirmed.chain_slot,
                registered_at=confirmed.observed_at,
            )
        )

    def _transfer_custody(self, session: Session, confirmed: ConfirmedChainEvent, snapshot: BatchSnapshot) -> None:
        batch = session.scalar(select(Batch).where(Batch.pda_address == snapshot.pda_address))
        if batch is None:
            raise ProjectionError("Cannot project transfer before the batch registration is indexed.")
        previous = str(confirmed.event.payload["previous_custodian"])
        destination = str(confirmed.event.payload["next_custodian"])
        if batch.batch_id != confirmed.event.payload.get("batch_id") or batch.current_custodian.wallet_address != previous:
            raise ProjectionError("Custody transition does not match the indexed history.")
        if batch.initial_quantity != confirmed.event.payload.get("initial_quantity"):
            raise ProjectionError("Transfer quantity does not match the registered batch quantity.")
        destination_actor = self._actor_for_wallet(session, destination)
        origin_actor_id = batch.current_custodian.id
        batch.current_custodian_actor_id = destination_actor.id
        event_id = f"{confirmed.transaction_signature}:{confirmed.event_index}"
        session.add(
            CustodyTransfer(
                batch_id=batch.id,
                origin_actor_id=origin_actor_id,
                destination_actor_id=destination_actor.id,
                quantity=batch.initial_quantity,
                expiry_days_at_transfer=(
                    date(1970, 1, 1) + timedelta(days=int(confirmed.event.payload["expiry_day"]))
                    - confirmed.observed_at.date()
                ).days,
                requested_at=confirmed.observed_at,
                confirmed_at=confirmed.observed_at,
                transaction_signature=confirmed.transaction_signature,
                chain_event_id=event_id,
                chain_slot=confirmed.chain_slot,
            )
        )

    def _transfer_quantity(self, session: Session, confirmed: ConfirmedChainEvent, snapshot: BatchSnapshot) -> None:
        """Project a confirmed on-chain stock movement without trusting it as public proof.

        This event deliberately does not update the legacy `current_custodian` field:
        a split batch can have stock at several facilities simultaneously.  The
        event is retained for dashboards, AI inputs, and reconciliation only.
        """

        batch = session.scalar(select(Batch).where(Batch.pda_address == snapshot.pda_address))
        if batch is None:
            raise ProjectionError("Cannot project quantity transfer before the batch registration is indexed.")
        payload = confirmed.event.payload
        source = str(payload["source_facility"])
        destination = str(payload["destination_facility"])
        quantity = payload["quantity"]
        resulting_balances = (
            payload["source_available_after"],
            payload["destination_available_after"],
            payload["destination_total_received_after"],
        )
        if (
            not isinstance(quantity, int)
            or quantity <= 0
            or any(not isinstance(value, int) or value < 0 for value in resulting_balances)
        ):
            raise ProjectionError("Quantity-transfer event contains invalid quantities.")
        source_actor = self._actor_for_wallet(session, source)
        destination_actor = self._actor_for_wallet(session, destination)
        if source_actor.id == destination_actor.id:
            raise ProjectionError("Quantity transfer source and destination must differ.")
        event_id = f"{confirmed.transaction_signature}:{confirmed.event_index}"
        session.add(
            CustodyTransfer(
                batch_id=batch.id,
                origin_actor_id=source_actor.id,
                destination_actor_id=destination_actor.id,
                quantity=quantity,
                expiry_days_at_transfer=(batch.expiry_date - confirmed.observed_at.date()).days,
                requested_at=confirmed.observed_at,
                confirmed_at=confirmed.observed_at,
                transaction_signature=confirmed.transaction_signature,
                chain_event_id=event_id,
                chain_slot=confirmed.chain_slot,
            )
        )

    def _recall_batch(self, session: Session, confirmed: ConfirmedChainEvent, snapshot: BatchSnapshot) -> None:
        batch = session.scalar(select(Batch).where(Batch.pda_address == snapshot.pda_address))
        if batch is None:
            raise ProjectionError("Cannot project recall before the batch registration is indexed.")
        if batch.batch_id != confirmed.event.payload.get("batch_id"):
            raise ProjectionError("Recall event batch ID does not match indexed batch.")
        if not snapshot.recall_status:
            raise ProjectionError("Recall event is not reflected in the Batch account state.")
        batch.recall_status = True

    def _record_temperature_checkpoint(
        self, session: Session, confirmed: ConfirmedChainEvent, snapshot: BatchSnapshot
    ) -> None:
        """Project an immutable, program-emitted manual point observation.

        The current batch custodian may have changed since the observation was
        made, so this method validates the signer against the mapped actor but
        deliberately does not compare it with today's `current_custodian`.
        The on-chain instruction already enforced that rule at event time.
        """

        batch = session.scalar(select(Batch).where(Batch.pda_address == snapshot.pda_address))
        if batch is None:
            raise ProjectionError("Cannot project checkpoint before the batch registration is indexed.")
        payload = confirmed.event.payload
        recorded_by = str(payload["recorded_by"])
        actor = self._actor_for_wallet(session, recorded_by)
        checkpoint_pda = str(payload["checkpoint"])
        existing = session.scalar(
            select(OperationalCheckpoint).where(OperationalCheckpoint.checkpoint_pda_address == checkpoint_pda)
        )
        if existing is not None:
            return
        stage_code = payload["stage"]
        status_code = payload["status"]
        if not isinstance(stage_code, int) or not isinstance(status_code, int):
            raise ProjectionError("Checkpoint event enum values are invalid.")
        try:
            stage = list(CheckpointStage)[stage_code]
            checkpoint_status = list(CheckpointStatus)[status_code]
        except IndexError as exc:
            raise ProjectionError("Checkpoint event enum value is unsupported.") from exc
        captured_at = payload["captured_at"]
        temperature_tenths = payload["temperature_tenths"]
        if not isinstance(captured_at, int) or (temperature_tenths is not None and not isinstance(temperature_tenths, int)):
            raise ProjectionError("Checkpoint event data has an invalid scalar value.")
        event_id = f"{confirmed.transaction_signature}:{confirmed.event_index}"
        session.add(
            OperationalCheckpoint(
                batch_id=batch.id,
                recorded_by_actor_id=actor.id,
                stage=stage,
                captured_at=datetime.fromtimestamp(captured_at, UTC),
                temperature_c=(temperature_tenths / 10) if temperature_tenths is not None else None,
                status=checkpoint_status,
                evidence_hash=payload["evidence_hash"],
                checkpoint_pda_address=checkpoint_pda,
                transaction_signature=confirmed.transaction_signature,
                chain_event_id=event_id,
                chain_slot=confirmed.chain_slot,
            )
        )
