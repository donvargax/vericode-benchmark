---------------------------- MODULE Tessera ----------------------------
(*
  An independent TLA+ model of the frozen Tessera contract.

  The action vocabulary is the closed trace vocabulary of spec/PROTOCOL.md
  plus the driver-only RequestResolution sentinel.  There is no step counter
  and no sequence state variable: the free-running specification is bounded
  by the constants, and the trace wrapper in Trace.tla carries the cursor.

  Decision records, prepared records, the applied identity map, and the
  version store are durable.  Epochs are durable and monotone; a crash
  clears only the volatile lease pool and parked set, and recovery raises
  the epoch.
*)
EXTENDS Naturals, FiniteSets, Sequences, TLC

CONSTANTS Cells, Keys, Values, Txns, Slots, Epochs, ReadTs, B, W

None == "none"
Commit == "commit"
Abort == "abort"

MaxEpoch == CHOOSE e \in Epochs : \A f \in Epochs : f <= e

VARIABLES
  epoch, holders, prepared, decision, commitTs, decisionEpoch,
  vote, applied, applyCount, versions, begun, readTs, requested, blocked,
  parked, lastRead, lastMutation

vars ==
  << epoch, holders, prepared, decision, commitTs, decisionEpoch,
     vote, applied, applyCount, versions, begun, readTs, requested, blocked,
     parked, lastRead, lastMutation >>

\* ---------------------------------------------------------------- helpers

EmptyWriteset == [k \in Keys |-> None]

EmptyPrepared == [active |-> FALSE, pts |-> 0, writeset |-> EmptyWriteset]

EmptyRead ==
  [ active |-> FALSE,
    cell |-> "none",
    key |-> "none",
    readTs |-> 0,
    value |-> "none",
    versionsAtRead |-> {},
    barrierAtRead |-> FALSE ]

EmptyMutation == [active |-> FALSE, action |-> "none", epoch |-> 0]

FixedOld == CHOOSE v \in Values : TRUE
FixedNew == CHOOSE v \in Values : v # FixedOld
FixedTxn == CHOOSE t \in Txns : TRUE

\* A deterministic write set per transaction and cell.
Writeset(t, c) ==
  [k \in Keys |-> IF t = FixedTxn THEN FixedOld ELSE FixedNew]

WritesetOfRecord(r) == r.writeset

PtsOfRecord(r) == r.pts

AppliedTs(c) == {0} \union {applied[c][t] : t \in Txns}

MaxAppliedTs(c) ==
  CHOOSE n \in AppliedTs(c) : \A m \in AppliedTs(c) : m <= n

PreparedTs(t) == {0} \union {PtsOfRecord(prepared[c][t]) : c \in Cells}

MaxPreparedTs(t) ==
  CHOOSE n \in PreparedTs(t) : \A m \in PreparedTs(t) : m <= n

CommittedTimes == {0} \union {commitTs[u] : u \in Txns}

MaxCommittedTs ==
  CHOOSE n \in CommittedTimes : \A m \in CommittedTimes : m <= n

MaxInt(a, b) == IF a > b THEN a ELSE b

HasVisible(vset, rts) == \E v \in vset : v.ts < rts

Visible(vset, rts) ==
  CHOOSE v \in vset :
    v.ts < rts
    /\ \A w \in vset :
         w.ts < rts => (w.ts < v.ts \/ (w.ts = v.ts /\ w.value = v.value))

Barrier(c, k, rts) ==
  \E t \in Txns :
    /\ prepared[c][t].active
    /\ decision[t] = None
    /\ prepared[c][t].pts < rts
    /\ prepared[c][t].writeset[k] # None

VersionAt(c, k, ts) == {v \in versions[c][k] : v.ts = ts}

ExpectedVersion(r, ts, k) ==
  IF WritesetOfRecord(r)[k] = None
  THEN {}
  ELSE {[ts |-> ts, value |-> WritesetOfRecord(r)[k]]}

AppliedExactlyOnce(c, t) ==
  \A k \in Keys : VersionAt(c, k, commitTs[t]) = ExpectedVersion(prepared[c][t], commitTs[t], k)

\* ----------------------------------------------------------- P operators

P1_DecisionAgreement ==
  /\ \A t \in Txns : decision[t] \in {None, Commit, Abort}
  /\ \A c \in Cells, t \in Txns : applied[c][t] # 0 => decision[t] = Commit
  /\ \A t \in Txns : decision[t] # None => decisionEpoch[t] <= epoch

P2_AppliedOnce ==
  /\ \A c \in Cells, t \in Txns : applyCount[c][t] <= 1
  /\ \A c \in Cells, t \in Txns :
       applied[c][t] # 0
       <=>
       (decision[t] = Commit
        /\ prepared[c][t].active
        /\ applied[c][t] = commitTs[t]
        /\ AppliedExactlyOnce(c, t))

P2_EventuallyApplied ==
  \A t \in Txns, c \in Cells :
    (decision[t] = Commit /\ prepared[c][t].active) ~> applied[c][t] # 0

P3_ReadVisibility ==
  ~lastRead.active
  \/ (HasVisible(lastRead.versionsAtRead, lastRead.readTs)
      /\ lastRead.value = (Visible(lastRead.versionsAtRead, lastRead.readTs)).value)

P3_NoValueUnderBarrier ==
  ~lastRead.active \/ ~lastRead.barrierAtRead

P4_NoAbortedVisible ==
  \A c \in Cells :
    \A k \in Keys :
      \A v \in versions[c][k] :
        \E t \in Txns : decision[t] = Commit /\ applied[c][t] = v.ts

P5_Progress ==
  \A t \in Txns :
    (begun[t] /\ requested[t] /\ decision[t] = None) ~> decision[t] # None

P6_NoStaleMutation ==
  /\ ~lastMutation.active \/ lastMutation.epoch = epoch
  /\ \A t \in Txns : decisionEpoch[t] <= epoch

P7_AppliedIdentity ==
  \A c \in Cells, t \in Txns : applied[c][t] # 0 => applyCount[c][t] = 1

\* ------------------------------------------------------------- base state

Init ==
  /\ epoch = 0
  /\ holders = {}
  /\ prepared = [c \in Cells |-> [t \in Txns |-> EmptyPrepared]]
  /\ decision = [t \in Txns |-> None]
  /\ commitTs = [t \in Txns |-> 0]
  /\ decisionEpoch = [t \in Txns |-> 0]
  /\ vote = [c \in Cells |-> [t \in Txns |-> None]]
  /\ applied = [c \in Cells |-> [t \in Txns |-> 0]]
  /\ applyCount = [c \in Cells |-> [t \in Txns |-> 0]]
  /\ versions = [c \in Cells |-> [k \in Keys |-> {}]]
  /\ begun = [t \in Txns |-> FALSE]
  /\ readTs = [t \in Txns |-> 0]
  /\ requested = [t \in Txns |-> FALSE]
  /\ blocked = [t \in Txns |-> FALSE]
  /\ parked = [t \in Txns |-> FALSE]
  /\ lastRead = EmptyRead
  /\ lastMutation = EmptyMutation

\* -------------------------------------------------------------- actions

Begin(t, ts) ==
  /\ ~begun[t]
  /\ ts \in ReadTs
  /\ begun' = [begun EXCEPT ![t] = TRUE]
  /\ readTs' = [readTs EXCEPT ![t] = ts]
  /\ UNCHANGED
       << epoch, holders, prepared, decision, commitTs,
          decisionEpoch, vote, applied, applyCount, versions, requested,
          blocked, parked, lastRead, lastMutation >>

ReadBlocked(t, c, k) ==
  /\ begun[t]
  /\ ~blocked[t]
  /\ Barrier(c, k, readTs[t])
  /\ blocked' = [blocked EXCEPT ![t] = TRUE]
  /\ lastRead' = EmptyRead
  /\ UNCHANGED
       << epoch, holders, prepared, decision, commitTs,
          decisionEpoch, vote, applied, applyCount, versions, begun, readTs,
          requested, parked, lastMutation >>

ReadVisible(t, c, k) ==
  /\ begun[t]
  /\ ~blocked[t]
  /\ HasVisible(versions[c][k], readTs[t])
  /\ ~Barrier(c, k, readTs[t])
  /\ lastRead' =
       [ active |-> TRUE,
         cell |-> c,
         key |-> k,
         readTs |-> readTs[t],
         value |-> (Visible(versions[c][k], readTs[t])).value,
         versionsAtRead |-> versions[c][k],
         barrierAtRead |-> FALSE ]
  /\ UNCHANGED
       << epoch, holders, prepared, decision, commitTs,
          decisionEpoch, vote, applied, applyCount, versions, begun, readTs,
          requested, blocked, parked, lastMutation >>

Write(t, c, k) ==
  /\ begun[t]
  /\ decision[t] = None
  /\ UNCHANGED vars

Prepare(t, c) ==
  /\ begun[t]
  /\ ~prepared[c][t].active
  /\ decision[t] = None
  /\ t \in holders
  /\ LET newPts == IF readTs[t] > MaxAppliedTs(c)
                  THEN readTs[t] + 1
                  ELSE MaxAppliedTs(c) + 1
     IN prepared' =
       [prepared EXCEPT ![c][t] =
          [active |-> TRUE, pts |-> newPts, writeset |-> Writeset(t, c)]]
  /\ lastMutation' = [active |-> TRUE, action |-> "prepare", epoch |-> epoch]
  /\ UNCHANGED
       << epoch, holders, decision, commitTs, decisionEpoch, vote,
          applied, applyCount, versions, begun, readTs, requested, blocked,
          parked, lastRead >>

Vote(t, c, yes) ==
  /\ prepared[c][t].active
  /\ vote[c][t] = None
  /\ yes \in BOOLEAN
  /\ vote' = [vote EXCEPT ![c][t] = IF yes THEN "yes" ELSE "no"]
  /\ UNCHANGED
       << epoch, holders, prepared, decision, commitTs,
          decisionEpoch, applied, applyCount, versions, begun, readTs,
          requested, blocked, parked, lastRead, lastMutation >>

Decide(t, d) ==
  /\ begun[t]
  /\ decision[t] = None
  /\ t \in holders
  /\ d \in {Commit, Abort}
  /\ (d = Abort
      \/ \A c \in Cells : prepared[c][t].active => vote[c][t] = "yes")
  /\ decision' = [decision EXCEPT ![t] = d]
  /\ commitTs' = [commitTs EXCEPT ![t] = IF d = Commit THEN MaxInt(MaxPreparedTs(t), MaxCommittedTs) + 1 ELSE 0]
  /\ decisionEpoch' = [decisionEpoch EXCEPT ![t] = epoch]
  /\ lastMutation' = [active |-> TRUE, action |-> "decide", epoch |-> epoch]
  /\ UNCHANGED
       << epoch, holders, prepared, vote, applied, applyCount,
          versions, begun, readTs, requested, blocked, parked, lastRead >>

Apply(t, c) ==
  /\ decision[t] = Commit
  /\ prepared[c][t].active
  /\ applied[c][t] = 0
  /\ t \in holders
  /\ LET ws == prepared[c][t].writeset IN
     LET ts == commitTs[t] IN
     /\ versions' =
          [versions EXCEPT ![c] =
             [k \in Keys |->
                IF ws[k] = None
                THEN versions[c][k]
                ELSE versions[c][k] \union {[ts |-> ts, value |-> ws[k]]}]]
  /\ applied' = [applied EXCEPT ![c][t] = commitTs[t]]
  /\ applyCount' = [applyCount EXCEPT ![c][t] = applyCount[c][t] + 1]
  /\ lastMutation' = [active |-> TRUE, action |-> "apply", epoch |-> epoch]
  /\ UNCHANGED
       << epoch, holders, prepared, decision, commitTs,
          decisionEpoch, vote, begun, readTs, requested, blocked, parked,
          lastRead >>

AbortCell(t, c) ==
  /\ prepared[c][t].active
  /\ decision[t] \in {None, Abort}
  /\ t \in holders
  /\ decision' = [decision EXCEPT ![t] = Abort]
  /\ commitTs' = [commitTs EXCEPT ![t] = 0]
  /\ decisionEpoch' = [decisionEpoch EXCEPT ![t] = epoch]
  /\ prepared' = [prepared EXCEPT ![c][t] = EmptyPrepared]
  /\ lastMutation' = [active |-> TRUE, action |-> "abort", epoch |-> epoch]
  /\ UNCHANGED
       << epoch, holders, vote, applied, applyCount, versions,
          begun, readTs, requested, blocked, parked, lastRead >>

Acquire(owner) ==
  /\ owner \notin holders
  /\ Cardinality(holders) < Slots
  /\ holders' = holders \union {owner}
  /\ UNCHANGED
       << epoch, prepared, decision, commitTs, decisionEpoch, vote,
          applied, applyCount, versions, begun, readTs, requested, blocked,
          parked, lastRead, lastMutation >>

Release(owner) ==
  /\ owner \in holders
  /\ holders' = holders \ {owner}
  /\ UNCHANGED
       << epoch, prepared, decision, commitTs, decisionEpoch, vote,
          applied, applyCount, versions, begun, readTs, requested, blocked,
          parked, lastRead, lastMutation >>

Park(t, reason) ==
  /\ begun[t]
  /\ t \notin holders
  /\ ~parked[t]
  /\ parked' = [parked EXCEPT ![t] = TRUE]
  /\ UNCHANGED
       << epoch, holders, prepared, decision, commitTs,
          decisionEpoch, vote, applied, applyCount, versions, begun, readTs,
          requested, blocked, lastRead, lastMutation >>

Wake(t) ==
  /\ parked[t]
  /\ parked' = [parked EXCEPT ![t] = FALSE]
  /\ blocked' = [blocked EXCEPT ![t] = FALSE]
  /\ UNCHANGED
       << epoch, holders, prepared, decision, commitTs,
          decisionEpoch, vote, applied, applyCount, versions, begun, readTs,
          requested, lastRead, lastMutation >>

Recover ==
  /\ epoch < MaxEpoch
  /\ epoch' = epoch + 1
  /\ holders' = {}
  /\ parked' = [t \in Txns |-> FALSE]
  /\ blocked' = [t \in Txns |-> FALSE]
  /\ lastMutation' = [active |-> TRUE, action |-> "recover", epoch |-> epoch + 1]
  /\ UNCHANGED
       << prepared, decision, commitTs, decisionEpoch, vote,
          applied, applyCount, versions, begun, readTs, requested, lastRead >>

Crash ==
  /\ holders' = {}
  /\ parked' = [t \in Txns |-> FALSE]
  /\ blocked' = [t \in Txns |-> FALSE]
  /\ UNCHANGED
       << epoch, prepared, decision, commitTs, decisionEpoch, vote,
          applied, applyCount, versions, begun, readTs, requested, lastRead,
          lastMutation >>

RequestResolution(t) ==
  /\ begun[t]
  /\ ~requested[t]
  /\ requested' = [requested EXCEPT ![t] = TRUE]
  /\ UNCHANGED
       << epoch, holders, prepared, decision, commitTs,
          decisionEpoch, vote, applied, applyCount, versions, begun, readTs,
          blocked, parked, lastRead, lastMutation >>

EventStep ==
  \/ \E t \in Txns, ts \in ReadTs : Begin(t, ts)
  \/ \E t \in Txns, c \in Cells, k \in Keys : ReadBlocked(t, c, k)
  \/ \E t \in Txns, c \in Cells, k \in Keys : ReadVisible(t, c, k)
  \/ \E t \in Txns, c \in Cells, k \in Keys : Write(t, c, k)
  \/ \E t \in Txns, c \in Cells : Prepare(t, c)
  \/ \E t \in Txns, c \in Cells, yes \in BOOLEAN : Vote(t, c, yes)
  \/ \E t \in Txns, d \in {Commit, Abort} : Decide(t, d)
  \/ \E t \in Txns, c \in Cells : Apply(t, c)
  \/ \E t \in Txns, c \in Cells : AbortCell(t, c)
  \/ \E owner \in Txns : Acquire(owner)
  \/ \E owner \in Txns : Release(owner)
  \/ \E t \in Txns, reason \in {"slot-unavailable", "await-reader", "await-prepare", "prepared-barrier"} : Park(t, reason)
  \/ \E t \in Txns : Wake(t)
  \/ Recover
  \/ Crash

Terminated ==
  /\ \A t \in Txns : (begun[t] /\ requested[t]) => decision[t] # None
  /\ \A c \in Cells, t \in Txns :
       (decision[t] = Commit /\ prepared[c][t].active) => applied[c][t] # 0
  /\ UNCHANGED vars

Next ==
  \/ EventStep
  \/ \E t \in Txns : RequestResolution(t)
  \/ Terminated

NextFaultFree ==
  \/ \E t \in Txns, ts \in ReadTs : Begin(t, ts)
  \/ \E t \in Txns, c \in Cells, k \in Keys : ReadBlocked(t, c, k)
  \/ \E t \in Txns, c \in Cells, k \in Keys : ReadVisible(t, c, k)
  \/ \E t \in Txns, c \in Cells, k \in Keys : Write(t, c, k)
  \/ \E t \in Txns, c \in Cells : Prepare(t, c)
  \/ \E t \in Txns, c \in Cells, yes \in BOOLEAN : Vote(t, c, yes)
  \/ \E t \in Txns, d \in {Commit, Abort} : Decide(t, d)
  \/ \E t \in Txns, c \in Cells : Apply(t, c)
  \/ \E t \in Txns, c \in Cells : AbortCell(t, c)
  \/ \E owner \in Txns : Acquire(owner)
  \/ \E owner \in Txns : Release(owner)
  \/ \E t \in Txns, reason \in {"slot-unavailable", "await-reader", "await-prepare", "prepared-barrier"} : Park(t, reason)
  \/ \E t \in Txns : Wake(t)
  \/ \E t \in Txns : RequestResolution(t)
  \/ Terminated

Advance(t) ==
  \/ \E c \in Cells, k \in Keys : ReadBlocked(t, c, k)
  \/ \E c \in Cells, k \in Keys : ReadVisible(t, c, k)
  \/ \E c \in Cells : Prepare(t, c)
  \/ \E c \in Cells, yes \in BOOLEAN : Vote(t, c, yes)
  \/ \E d \in {Commit, Abort} : Decide(t, d)
  \/ \E c \in Cells : Apply(t, c)
  \/ \E c \in Cells : AbortCell(t, c)
  \/ Acquire(t)
  \/ Release(t)
  \/ \E reason \in {"slot-unavailable", "await-reader", "await-prepare", "prepared-barrier"} : Park(t, reason)
  \/ Wake(t)

P5_Enabled ==
  \A t \in Txns :
    (begun[t] /\ requested[t] /\ decision[t] = None) => ENABLED Advance(t)

Fairness ==
  \A t \in Txns :
    /\ SF_vars(Acquire(t))
    /\ SF_vars(Release(t))
    /\ SF_vars(Wake(t))
    /\ SF_vars((\E d \in {Commit, Abort} : Decide(t, d)))
    /\ \A c \in Cells :
         /\ SF_vars(Prepare(t, c))
         /\ SF_vars(Apply(t, c))
         /\ SF_vars(AbortCell(t, c))
         /\ SF_vars((\E y \in BOOLEAN : Vote(t, c, y)))

Spec == Init /\ [][Next]_vars /\ Fairness
SpecFaultFree == Init /\ [][NextFaultFree]_vars /\ Fairness

=============================================================================
