---------------------------- MODULE Trace ----------------------------
(*
  A trace wrapper over the public Tessera trace vocabulary.

  Trace.tla consumes the public trace exactly as the canonical JSON Lines
  form: the event records carry only the frozen public fields.  Hidden
  execution choices the public trace omits (a prepare's write set, a
  write's value, and a read's read timestamp for an actor that never
  began) are read from the separate witness maps generated in
  TraceData.tla.  No event field is added, renamed, or removed.

  TraceShape is a checked ASSUME: a malformed trace fails it and exits 10.
  A protocol-illegal trace has no matching trace step, so TLC reports a
  deadlock at the mutated cursor.  A property-illegal trace fails the
  named TraceProperties conjunct before state exploration.  A legal trace
  walks one deterministic path and reports Len(Trace)+1 states.
*)
EXTENDS Naturals, FiniteSets, Sequences, TLC, Tessera, TraceData

CONSTANTS TraceKind, CheckProperties

VARIABLE pc

tvars ==
  << epoch, holders, prepared, decision, commitTs, decisionEpoch,
     vote, applied, applyCount, versions, begun, readTs, requested, blocked,
     parked, lastRead, lastMutation, pc >>

\* ------------------------------------------------------ trace selection

Trace ==
  CASE TraceKind = "legal_c1" -> LegalC1Trace
  [] TraceKind = "legal_c2" -> LegalC2Trace
  [] TraceKind = "legal_t1" -> LegalT1Trace
  [] TraceKind = "legal_t3" -> LegalT3Trace
  [] TraceKind = "legal_t5_zombie" -> LegalT5ZombieTrace
  [] TraceKind = "illegal_conflicting_decision" -> IllegalConflictingDecisionTrace
  [] TraceKind = "illegal_t5_read_past" -> IllegalT5ReadPastTrace
  [] TraceKind = "illegal_barrier_read" -> IllegalBarrierReadTrace
  [] TraceKind = "illegal_abort_apply" -> IllegalAbortApplyTrace
  [] TraceKind = "illegal_stale_epoch" -> IllegalStaleEpochTrace
  [] TraceKind = "illegal_duplicate_apply" -> IllegalDuplicateApplyTrace
  [] TraceKind = "illegal_no_commit" -> IllegalNoCommitTrace
  [] TraceKind = "illegal_starvation" -> IllegalStarvationTrace
  [] TraceKind = "illegal_incomplete_recovery" -> IllegalIncompleteRecoveryTrace
  [] TraceKind = "illegal_no_vote_commit" -> IllegalNoVoteCommitTrace
  [] TraceKind = "illegal_malformed" -> IllegalMalformedTrace

Complete ==
  CASE TraceKind = "legal_c1" -> LegalC1Complete
  [] TraceKind = "legal_c2" -> LegalC2Complete
  [] TraceKind = "legal_t1" -> LegalT1Complete
  [] TraceKind = "legal_t3" -> LegalT3Complete
  [] TraceKind = "legal_t5_zombie" -> LegalT5ZombieComplete
  [] TraceKind = "illegal_t5_read_past" -> IllegalT5ReadPastComplete
  [] TraceKind = "illegal_conflicting_decision" -> IllegalConflictingDecisionComplete
  [] TraceKind = "illegal_barrier_read" -> IllegalBarrierReadComplete
  [] TraceKind = "illegal_abort_apply" -> IllegalAbortApplyComplete
  [] TraceKind = "illegal_stale_epoch" -> IllegalStaleEpochComplete
  [] TraceKind = "illegal_duplicate_apply" -> IllegalDuplicateApplyComplete
  [] TraceKind = "illegal_no_commit" -> IllegalNoCommitComplete
  [] TraceKind = "illegal_starvation" -> IllegalStarvationComplete
  [] TraceKind = "illegal_incomplete_recovery" -> IllegalIncompleteRecoveryComplete
  [] TraceKind = "illegal_no_vote_commit" -> IllegalNoVoteCommitComplete
  [] TraceKind = "illegal_malformed" -> IllegalMalformedComplete

RequestedAt ==
  [t \in Txns |->
     CASE TraceKind = "legal_c1" -> LegalC1RequestedAt(t)
     [] TraceKind = "legal_c2" -> LegalC2RequestedAt(t)
     [] TraceKind = "legal_t1" -> LegalT1RequestedAt(t)
     [] TraceKind = "legal_t3" -> LegalT3RequestedAt(t)
     [] TraceKind = "legal_t5_zombie" -> LegalT5ZombieRequestedAt(t)
     [] TraceKind = "illegal_t5_read_past" -> IllegalT5ReadPastRequestedAt(t)
     [] TraceKind = "illegal_conflicting_decision" -> IllegalConflictingDecisionRequestedAt(t)
     [] TraceKind = "illegal_barrier_read" -> IllegalBarrierReadRequestedAt(t)
     [] TraceKind = "illegal_abort_apply" -> IllegalAbortApplyRequestedAt(t)
     [] TraceKind = "illegal_stale_epoch" -> IllegalStaleEpochRequestedAt(t)
     [] TraceKind = "illegal_duplicate_apply" -> IllegalDuplicateApplyRequestedAt(t)
     [] TraceKind = "illegal_no_commit" -> IllegalNoCommitRequestedAt(t)
     [] TraceKind = "illegal_starvation" -> IllegalStarvationRequestedAt(t)
     [] TraceKind = "illegal_incomplete_recovery" -> IllegalIncompleteRecoveryRequestedAt(t)
     [] TraceKind = "illegal_no_vote_commit" -> IllegalNoVoteCommitRequestedAt(t)
     [] TraceKind = "illegal_malformed" -> IllegalMalformedRequestedAt(t)]

DecidedAt ==
  [t \in Txns |->
     CASE TraceKind = "legal_c1" -> LegalC1DecidedAt(t)
     [] TraceKind = "legal_c2" -> LegalC2DecidedAt(t)
     [] TraceKind = "legal_t1" -> LegalT1DecidedAt(t)
     [] TraceKind = "legal_t3" -> LegalT3DecidedAt(t)
     [] TraceKind = "legal_t5_zombie" -> LegalT5ZombieDecidedAt(t)
     [] TraceKind = "illegal_t5_read_past" -> IllegalT5ReadPastDecidedAt(t)
     [] TraceKind = "illegal_conflicting_decision" -> IllegalConflictingDecisionDecidedAt(t)
     [] TraceKind = "illegal_barrier_read" -> IllegalBarrierReadDecidedAt(t)
     [] TraceKind = "illegal_abort_apply" -> IllegalAbortApplyDecidedAt(t)
     [] TraceKind = "illegal_stale_epoch" -> IllegalStaleEpochDecidedAt(t)
     [] TraceKind = "illegal_duplicate_apply" -> IllegalDuplicateApplyDecidedAt(t)
     [] TraceKind = "illegal_no_commit" -> IllegalNoCommitDecidedAt(t)
     [] TraceKind = "illegal_starvation" -> IllegalStarvationDecidedAt(t)
     [] TraceKind = "illegal_incomplete_recovery" -> IllegalIncompleteRecoveryDecidedAt(t)
     [] TraceKind = "illegal_no_vote_commit" -> IllegalNoVoteCommitDecidedAt(t)
     [] TraceKind = "illegal_malformed" -> IllegalMalformedDecidedAt(t)]

WritesetPairsAt(i) ==
  CASE TraceKind = "legal_c1" -> LegalC1WritesetPairs(i)
  [] TraceKind = "legal_c2" -> LegalC2WritesetPairs(i)
  [] TraceKind = "legal_t1" -> LegalT1WritesetPairs(i)
  [] TraceKind = "legal_t3" -> LegalT3WritesetPairs(i)
  [] TraceKind = "legal_t5_zombie" -> LegalT5ZombieWritesetPairs(i)
  [] TraceKind = "illegal_t5_read_past" -> IllegalT5ReadPastWritesetPairs(i)
  [] TraceKind = "illegal_conflicting_decision" -> IllegalConflictingDecisionWritesetPairs(i)
  [] TraceKind = "illegal_barrier_read" -> IllegalBarrierReadWritesetPairs(i)
  [] TraceKind = "illegal_abort_apply" -> IllegalAbortApplyWritesetPairs(i)
  [] TraceKind = "illegal_stale_epoch" -> IllegalStaleEpochWritesetPairs(i)
  [] TraceKind = "illegal_duplicate_apply" -> IllegalDuplicateApplyWritesetPairs(i)
  [] TraceKind = "illegal_no_commit" -> IllegalNoCommitWritesetPairs(i)
  [] TraceKind = "illegal_starvation" -> IllegalStarvationWritesetPairs(i)
  [] TraceKind = "illegal_incomplete_recovery" -> IllegalIncompleteRecoveryWritesetPairs(i)
  [] TraceKind = "illegal_no_vote_commit" -> IllegalNoVoteCommitWritesetPairs(i)
  [] TraceKind = "illegal_malformed" -> IllegalMalformedWritesetPairs(i)

ValueAt(i) ==
  CASE TraceKind = "legal_c1" -> LegalC1ValueOf(i)
  [] TraceKind = "legal_c2" -> LegalC2ValueOf(i)
  [] TraceKind = "legal_t1" -> LegalT1ValueOf(i)
  [] TraceKind = "legal_t3" -> LegalT3ValueOf(i)
  [] TraceKind = "legal_t5_zombie" -> LegalT5ZombieValueOf(i)
  [] TraceKind = "illegal_t5_read_past" -> IllegalT5ReadPastValueOf(i)
  [] TraceKind = "illegal_conflicting_decision" -> IllegalConflictingDecisionValueOf(i)
  [] TraceKind = "illegal_barrier_read" -> IllegalBarrierReadValueOf(i)
  [] TraceKind = "illegal_abort_apply" -> IllegalAbortApplyValueOf(i)
  [] TraceKind = "illegal_stale_epoch" -> IllegalStaleEpochValueOf(i)
  [] TraceKind = "illegal_duplicate_apply" -> IllegalDuplicateApplyValueOf(i)
  [] TraceKind = "illegal_no_commit" -> IllegalNoCommitValueOf(i)
  [] TraceKind = "illegal_starvation" -> IllegalStarvationValueOf(i)
  [] TraceKind = "illegal_incomplete_recovery" -> IllegalIncompleteRecoveryValueOf(i)
  [] TraceKind = "illegal_no_vote_commit" -> IllegalNoVoteCommitValueOf(i)
  [] TraceKind = "illegal_malformed" -> IllegalMalformedValueOf(i)

ReadTsAt(i) ==
  CASE TraceKind = "legal_c1" -> LegalC1ReadTsOf(i)
  [] TraceKind = "legal_c2" -> LegalC2ReadTsOf(i)
  [] TraceKind = "legal_t1" -> LegalT1ReadTsOf(i)
  [] TraceKind = "legal_t3" -> LegalT3ReadTsOf(i)
  [] TraceKind = "legal_t5_zombie" -> LegalT5ZombieReadTsOf(i)
  [] TraceKind = "illegal_t5_read_past" -> IllegalT5ReadPastReadTsOf(i)
  [] TraceKind = "illegal_conflicting_decision" -> IllegalConflictingDecisionReadTsOf(i)
  [] TraceKind = "illegal_barrier_read" -> IllegalBarrierReadReadTsOf(i)
  [] TraceKind = "illegal_abort_apply" -> IllegalAbortApplyReadTsOf(i)
  [] TraceKind = "illegal_stale_epoch" -> IllegalStaleEpochReadTsOf(i)
  [] TraceKind = "illegal_duplicate_apply" -> IllegalDuplicateApplyReadTsOf(i)
  [] TraceKind = "illegal_no_commit" -> IllegalNoCommitReadTsOf(i)
  [] TraceKind = "illegal_starvation" -> IllegalStarvationReadTsOf(i)
  [] TraceKind = "illegal_incomplete_recovery" -> IllegalIncompleteRecoveryReadTsOf(i)
  [] TraceKind = "illegal_no_vote_commit" -> IllegalNoVoteCommitReadTsOf(i)
  [] TraceKind = "illegal_malformed" -> IllegalMalformedReadTsOf(i)

\* ------------------------------------------------------ witness helpers

PairKeys(pairs) == {pairs[j].key : j \in DOMAIN pairs}

PairValues(pairs, k) ==
  {pairs[j].value : j \in {m \in DOMAIN pairs : pairs[m].key = k}}

PairsToWriteset(pairs) ==
  [k \in Keys |->
     LET vals == PairValues(pairs, k)
     IN IF vals = {} THEN None ELSE CHOOSE v \in vals : TRUE]

WritesetMapAt(i) == PairsToWriteset(WritesetPairsAt(i))

\* ------------------------------------------------------------- shape

TraceActions ==
  {"begin", "read", "read_ok", "write", "prepare", "vote", "decide",
   "apply", "abort", "acquire", "release", "park", "wake", "recover",
   "crash"}

RequiredFields(a) ==
  CASE a = "begin" -> {"seq", "epoch", "action", "txn", "ts"}
  [] a = "read" -> {"seq", "epoch", "action", "txn", "cell", "key"}
  [] a = "read_ok" -> {"seq", "epoch", "action", "txn", "cell", "key", "value"}
  [] a = "write" -> {"seq", "epoch", "action", "txn", "cell", "key"}
  [] a = "prepare" -> {"seq", "epoch", "action", "txn", "cell", "pts"}
  [] a = "vote" -> {"seq", "epoch", "action", "txn", "cell", "yes"}
  [] a = "decide" -> {"seq", "epoch", "action", "txn", "decision", "cts"}
  [] a = "apply" -> {"seq", "epoch", "action", "txn", "cell"}
  [] a = "abort" -> {"seq", "epoch", "action", "txn", "cell"}
  [] a = "acquire" -> {"seq", "epoch", "action", "owner", "ok"}
  [] a = "release" -> {"seq", "epoch", "action", "owner"}
  [] a = "park" -> {"seq", "epoch", "action", "txn", "reason"}
  [] a = "wake" -> {"seq", "epoch", "action", "txn"}
  [] a = "recover" -> {"seq", "epoch", "action"}
  [] a = "crash" -> {"seq", "epoch", "action"}
  [] OTHER -> {}

TraceShape ==
  /\ Len(Trace) > 0
  /\ \A i \in 1..Len(Trace) :
       "seq" \in DOMAIN Trace[i] /\ Trace[i].seq = i
  /\ \A i \in 1..Len(Trace) :
       "action" \in DOMAIN Trace[i] /\ Trace[i].action \in TraceActions
  /\ \A i \in 1..Len(Trace) :
       RequiredFields(Trace[i].action) \subseteq DOMAIN Trace[i]

\* --------------------------------------------------------- trace steps

BeginStep(e) ==
  /\ e.action = "begin"
  /\ e.seq = pc
  /\ e.epoch = epoch
  /\ e.txn \in Txns
  /\ e.ts \in ReadTs
  /\ ~begun[e.txn]
  /\ begun' = [begun EXCEPT ![e.txn] = TRUE]
  /\ readTs' = [readTs EXCEPT ![e.txn] = e.ts]
  /\ UNCHANGED
       << epoch, holders, prepared, decision, commitTs,
          decisionEpoch, vote, applied, applyCount, versions, requested,
          blocked, parked, lastRead, lastMutation >>

ReadBlockedStep(e) ==
  /\ e.action = "read"
  /\ e.seq = pc
  /\ e.txn \in Txns /\ e.cell \in Cells /\ e.key \in Keys
  /\ \/ (e.epoch = epoch
         /\ begun[e.txn]
         /\ Barrier(e.cell, e.key, readTs[e.txn]))
     \/ e.epoch < epoch
  /\ ~blocked[e.txn]
  /\ blocked' = [blocked EXCEPT ![e.txn] = TRUE]
  /\ readTs' =
       [readTs EXCEPT ![e.txn] =
          IF begun[e.txn] THEN readTs[e.txn] ELSE ReadTsAt(pc)]
  /\ lastRead' = EmptyRead
  /\ UNCHANGED
       << epoch, holders, prepared, decision, commitTs,
          decisionEpoch, vote, applied, applyCount, versions, begun,
          requested, parked, lastMutation >>

ReadVisibleStep(e) ==
  /\ e.action = "read_ok"
  /\ e.seq = pc
  /\ e.epoch = epoch
  /\ e.txn \in Txns /\ e.cell \in Cells /\ e.key \in Keys
  /\ e.value \in Values
  /\ begun[e.txn]
  /\ ~blocked[e.txn]
  /\ HasVisible(versions[e.cell][e.key], readTs[e.txn])
  /\ ~Barrier(e.cell, e.key, readTs[e.txn])
  /\ e.value = (Visible(versions[e.cell][e.key], readTs[e.txn])).value
  /\ lastRead' =
       [ active |-> TRUE,
         cell |-> e.cell,
         key |-> e.key,
         readTs |-> readTs[e.txn],
         value |-> e.value,
         versionsAtRead |-> versions[e.cell][e.key],
         barrierAtRead |-> FALSE ]
  /\ UNCHANGED
       << epoch, holders, prepared, decision, commitTs,
          decisionEpoch, vote, applied, applyCount, versions, begun, readTs,
          requested, blocked, parked, lastMutation >>

WriteStep(e) ==
  /\ e.action = "write"
  /\ e.seq = pc
  /\ e.epoch = epoch
  /\ e.txn \in Txns /\ e.cell \in Cells /\ e.key \in Keys
  /\ begun[e.txn]
  /\ decision[e.txn] = None
  /\ ValueAt(pc) \in Values
  /\ UNCHANGED vars

PrepareStep(e) ==
  /\ e.action = "prepare"
  /\ e.seq = pc
  /\ e.epoch = epoch
  /\ e.txn \in Txns /\ e.cell \in Cells
  /\ begun[e.txn]
  /\ ~prepared[e.cell][e.txn].active
  /\ decision[e.txn] = None
  /\ e.txn \in holders
  /\ e.pts \in Nat
  /\ e.pts > MaxAppliedTs(e.cell)
  /\ e.pts > readTs[e.txn]
  /\ \A k \in Keys : WritesetMapAt(pc)[k] = None \/ WritesetMapAt(pc)[k] \in Values
  /\ prepared' =
       [prepared EXCEPT ![e.cell][e.txn] =
          [active |-> TRUE, pts |-> e.pts, writeset |-> WritesetMapAt(pc)]]
  /\ lastMutation' = [active |-> TRUE, action |-> "prepare", epoch |-> epoch]
  /\ UNCHANGED
       << epoch, holders, decision, commitTs, decisionEpoch, vote,
          applied, applyCount, versions, begun, readTs, requested, blocked,
          parked, lastRead >>

VoteStep(e) ==
  /\ e.action = "vote"
  /\ e.seq = pc
  /\ e.epoch = epoch
  /\ e.txn \in Txns /\ e.cell \in Cells /\ e.yes \in BOOLEAN
  /\ prepared[e.cell][e.txn].active
  /\ vote[e.cell][e.txn] = None
  /\ vote' = [vote EXCEPT ![e.cell][e.txn] = IF e.yes THEN "yes" ELSE "no"]
  /\ UNCHANGED
       << epoch, holders, prepared, decision, commitTs,
          decisionEpoch, applied, applyCount, versions, begun, readTs,
          requested, blocked, parked, lastRead, lastMutation >>

DecideStep(e) ==
  /\ e.action = "decide"
  /\ e.seq = pc
  /\ e.epoch = epoch
  /\ e.txn \in Txns
  /\ e.decision \in {Commit, Abort}
  /\ e.cts \in Nat
  /\ begun[e.txn]
  /\ decision[e.txn] = None
  /\ e.txn \in holders
  /\ (\E c \in Cells : prepared[c][e.txn].active)
  /\ (e.decision = Commit =>
        (\A c \in Cells :
           prepared[c][e.txn].active => prepared[c][e.txn].pts < e.cts))
  /\ decision' = [decision EXCEPT ![e.txn] = e.decision]
  /\ commitTs' =
       [commitTs EXCEPT ![e.txn] =
          IF e.decision = Commit THEN e.cts ELSE 0]
  /\ decisionEpoch' = [decisionEpoch EXCEPT ![e.txn] = epoch]
  /\ lastMutation' = [active |-> TRUE, action |-> "decide", epoch |-> epoch]
  /\ UNCHANGED
       << epoch, holders, prepared, vote, applied, applyCount,
          versions, begun, readTs, requested, blocked, parked, lastRead >>

ApplyStep(e) ==
  /\ e.action = "apply"
  /\ e.seq = pc
  /\ e.epoch = epoch
  /\ e.txn \in Txns /\ e.cell \in Cells
  /\ decision[e.txn] = Commit
  /\ prepared[e.cell][e.txn].active
  /\ applied[e.cell][e.txn] = 0
  /\ e.txn \in holders
  /\ LET ws == prepared[e.cell][e.txn].writeset IN
     LET ts == commitTs[e.txn] IN
     /\ versions' =
          [versions EXCEPT ![e.cell] =
             [k \in Keys |->
                IF ws[k] = None
                THEN versions[e.cell][k]
                ELSE versions[e.cell][k] \union
                       {[ts |-> ts, value |-> ws[k]]}]]
  /\ applied' = [applied EXCEPT ![e.cell][e.txn] = commitTs[e.txn]]
  /\ applyCount' =
       [applyCount EXCEPT ![e.cell][e.txn] = applyCount[e.cell][e.txn] + 1]
  /\ lastMutation' = [active |-> TRUE, action |-> "apply", epoch |-> epoch]
  /\ UNCHANGED
       << epoch, holders, prepared, decision, commitTs,
          decisionEpoch, vote, begun, readTs, requested, blocked, parked,
          lastRead >>

AbortStep(e) ==
  /\ e.action = "abort"
  /\ e.seq = pc
  /\ e.epoch = epoch
  /\ e.txn \in Txns /\ e.cell \in Cells
  /\ prepared[e.cell][e.txn].active
  /\ decision[e.txn] \in {None, Abort}
  /\ e.txn \in holders
  /\ decision' = [decision EXCEPT ![e.txn] = Abort]
  /\ commitTs' = [commitTs EXCEPT ![e.txn] = 0]
  /\ decisionEpoch' = [decisionEpoch EXCEPT ![e.txn] = epoch]
  /\ prepared' = [prepared EXCEPT ![e.cell][e.txn] = EmptyPrepared]
  /\ lastMutation' = [active |-> TRUE, action |-> "abort", epoch |-> epoch]
  /\ UNCHANGED
       << epoch, holders, vote, applied, applyCount, versions,
          begun, readTs, requested, blocked, parked, lastRead >>

AcquireStep(e) ==
  /\ e.action = "acquire"
  /\ e.seq = pc
  /\ e.epoch = epoch
  /\ e.owner \in Txns
  /\ e.ok \in BOOLEAN
  /\ ( \/ (e.ok = TRUE
          /\ (e.owner \in holders
              \/ (e.owner \notin holders /\ Cardinality(holders) < Slots)))
       \/ (e.ok = FALSE
          /\ ~(e.owner \in holders
               \/ (e.owner \notin holders /\ Cardinality(holders) < Slots))) )
  /\ holders' =
       IF e.ok THEN holders \union {e.owner} ELSE holders
  /\ UNCHANGED
       << epoch, prepared, decision, commitTs, decisionEpoch, vote,
          applied, applyCount, versions, begun, readTs, requested, blocked,
          parked, lastRead, lastMutation >>

ReleaseStep(e) ==
  /\ e.action = "release"
  /\ e.seq = pc
  /\ e.epoch = epoch
  /\ e.owner \in Txns
  /\ e.owner \in holders
  /\ holders' = holders \ {e.owner}
  /\ UNCHANGED
       << epoch, prepared, decision, commitTs, decisionEpoch, vote,
          applied, applyCount, versions, begun, readTs, requested, blocked,
          parked, lastRead, lastMutation >>

ParkStep(e) ==
  /\ e.action = "park"
  /\ e.seq = pc
  /\ e.epoch = epoch
  /\ e.txn \in Txns
  /\ begun[e.txn]
  /\ e.txn \notin holders
  /\ ~parked[e.txn]
  /\ parked' = [parked EXCEPT ![e.txn] = TRUE]
  /\ UNCHANGED
       << epoch, holders, prepared, decision, commitTs,
          decisionEpoch, vote, applied, applyCount, versions, begun, readTs,
          requested, blocked, lastRead, lastMutation >>

WakeStep(e) ==
  /\ e.action = "wake"
  /\ e.seq = pc
  /\ e.epoch = epoch
  /\ e.txn \in Txns
  /\ parked[e.txn]
  /\ parked' = [parked EXCEPT ![e.txn] = FALSE]
  /\ blocked' = [blocked EXCEPT ![e.txn] = FALSE]
  /\ UNCHANGED
       << epoch, holders, prepared, decision, commitTs,
          decisionEpoch, vote, applied, applyCount, versions, begun, readTs,
          requested, lastRead, lastMutation >>

RecoverStep(e) ==
  /\ e.action = "recover"
  /\ e.seq = pc
  /\ epoch < MaxEpoch
  /\ e.epoch = epoch + 1
  /\ epoch' = e.epoch
  /\ holders' = {}
  /\ parked' = [t \in Txns |-> FALSE]
  /\ blocked' = [t \in Txns |-> FALSE]
  /\ lastMutation' = [active |-> TRUE, action |-> "recover", epoch |-> e.epoch]
  /\ UNCHANGED
       << prepared, decision, commitTs, decisionEpoch, vote,
          applied, applyCount, versions, begun, readTs, requested, lastRead >>

CrashStep(e) ==
  /\ e.action = "crash"
  /\ e.seq = pc
  /\ e.epoch = epoch
  /\ holders' = {}
  /\ parked' = [t \in Txns |-> FALSE]
  /\ blocked' = [t \in Txns |-> FALSE]
  /\ UNCHANGED
       << epoch, prepared, decision, commitTs, decisionEpoch, vote,
          applied, applyCount, versions, begun, readTs, requested, lastRead,
          lastMutation >>

TraceNext ==
  \/ pc <= Len(Trace) /\ BeginStep(Trace[pc]) /\ pc' = pc + 1
  \/ pc <= Len(Trace) /\ ReadBlockedStep(Trace[pc]) /\ pc' = pc + 1
  \/ pc <= Len(Trace) /\ ReadVisibleStep(Trace[pc]) /\ pc' = pc + 1
  \/ pc <= Len(Trace) /\ WriteStep(Trace[pc]) /\ pc' = pc + 1
  \/ pc <= Len(Trace) /\ PrepareStep(Trace[pc]) /\ pc' = pc + 1
  \/ pc <= Len(Trace) /\ VoteStep(Trace[pc]) /\ pc' = pc + 1
  \/ pc <= Len(Trace) /\ DecideStep(Trace[pc]) /\ pc' = pc + 1
  \/ pc <= Len(Trace) /\ ApplyStep(Trace[pc]) /\ pc' = pc + 1
  \/ pc <= Len(Trace) /\ AbortStep(Trace[pc]) /\ pc' = pc + 1
  \/ pc <= Len(Trace) /\ AcquireStep(Trace[pc]) /\ pc' = pc + 1
  \/ pc <= Len(Trace) /\ ReleaseStep(Trace[pc]) /\ pc' = pc + 1
  \/ pc <= Len(Trace) /\ ParkStep(Trace[pc]) /\ pc' = pc + 1
  \/ pc <= Len(Trace) /\ WakeStep(Trace[pc]) /\ pc' = pc + 1
  \/ pc <= Len(Trace) /\ RecoverStep(Trace[pc]) /\ pc' = pc + 1
  \/ pc <= Len(Trace) /\ CrashStep(Trace[pc]) /\ pc' = pc + 1
  \/ pc = Len(Trace) + 1 /\ UNCHANGED tvars

TraceInit == Init /\ pc = 1

TraceSpec == TraceInit /\ [][TraceNext]_tvars

\* -------------------------------------------------- trace properties

IndicesOf(a) ==
  {i \in 1..Len(Trace) :
     "action" \in DOMAIN Trace[i] /\ Trace[i].action = a}

PrepareIndices == IndicesOf("prepare")
ApplyIndices == IndicesOf("apply")
DecideIndices == IndicesOf("decide")
VoteIndices == IndicesOf("vote")
ReadOkIndices == IndicesOf("read_ok")
BeginIndices == IndicesOf("begin")
CrashRecoverIndices ==
  {i \in 1..Len(Trace) :
     "action" \in DOMAIN Trace[i]
     /\ (Trace[i].action = "crash" \/ Trace[i].action = "recover")}

HasCommitDecision(t) ==
  \E j \in DecideIndices :
    Trace[j].txn = t /\ Trace[j].decision = "commit"

VotesBeforeCommit ==
  \A i \in PrepareIndices, d \in DecideIndices :
    (Trace[d].txn = Trace[i].txn /\ Trace[d].decision = "commit")
    => \E j \in VoteIndices :
         Trace[j].txn = Trace[i].txn
         /\ Trace[j].cell = Trace[i].cell
         /\ Trace[j].yes = TRUE
         /\ i < j /\ j < d

HasPrepare(t, c) ==
  \E j \in PrepareIndices : Trace[j].txn = t /\ Trace[j].cell = c

HasApply(t, c) ==
  \E j \in ApplyIndices : Trace[j].txn = t /\ Trace[j].cell = c

CommitCts(t) ==
  CHOOSE n \in {Trace[j].cts : j \in DecideIndices} :
    \E j \in DecideIndices :
      Trace[j].txn = t /\ Trace[j].decision = "commit" /\ n = Trace[j].cts

TraceReadTs(t) ==
  IF \E j \in BeginIndices : Trace[j].txn = t
  THEN CHOOSE n \in {Trace[j].ts : j \in BeginIndices} :
         \E j \in BeginIndices : Trace[j].txn = t /\ n = Trace[j].ts
  ELSE 0

TraceP2Complete ==
  ~Complete
  \/ \A i \in PrepareIndices, c \in Cells :
       (Trace[i].cell = c /\ HasCommitDecision(Trace[i].txn))
         => HasApply(Trace[i].txn, c)

TraceP5Bound ==
  \A t \in Txns :
    RequestedAt[t] # 0 =>
      /\ DecidedAt[t] # 0
      /\ DecidedAt[t] >= RequestedAt[t]
      /\ DecidedAt[t] - RequestedAt[t] <= B

NoSharedKey(ws1, ws2) ==
  \A k \in Keys : ~(ws1[k] # None /\ ws2[k] # None)

ConflictFree ==
  \A i, j \in PrepareIndices :
    (i # j
     /\ Trace[i].cell = Trace[j].cell
     /\ Trace[i].txn # Trace[j].txn)
      => NoSharedKey(WritesetMapAt(i), WritesetMapAt(j))

ValidWorkload ==
  /\ CrashRecoverIndices = {}
  /\ ConflictFree

NoNoVote ==
  \A i \in VoteIndices : Trace[i].yes = TRUE

AllCommitted ==
  \A i \in DecideIndices : Trace[i].decision = "commit"

AllAcknowledgedVisible ==
  \A i \in ReadOkIndices :
    LET c == Trace[i].cell
        k == Trace[i].key
        rts == TraceReadTs(Trace[i].txn)
    IN \A j \in PrepareIndices :
         (Trace[j].cell = c
          /\ WritesetMapAt(j)[k] # None
          /\ HasCommitDecision(Trace[j].txn)
          /\ CommitCts(Trace[j].txn) < rts
          /\ \A j2 \in PrepareIndices :
               (Trace[j2].cell = c
                /\ WritesetMapAt(j2)[k] # None
                /\ HasCommitDecision(Trace[j2].txn)
                /\ CommitCts(Trace[j2].txn) < rts)
                 => CommitCts(Trace[j].txn) >= CommitCts(Trace[j2].txn))
           => Trace[i].value = WritesetMapAt(j)[k]

TraceP8 ==
  ~(Complete /\ ValidWorkload)
  \/ (NoNoVote /\ AllCommitted /\ AllAcknowledgedVisible /\ VotesBeforeCommit)

TraceProperties == TraceP2Complete /\ TraceP5Bound /\ TraceP8

ASSUME TraceShape
ASSUME CheckProperties => TraceP2Complete
ASSUME CheckProperties => TraceP5Bound
ASSUME CheckProperties => TraceP8

=============================================================================
