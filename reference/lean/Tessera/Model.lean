/-
The concrete Tessera trace model.

The trace vocabulary is closed: fifteen actions with the fields fixed in
`spec/PROTOCOL.md` and `harness/trace.py`.  `step` is the transition relation
and `check` is the executable validator.
-/

namespace Tessera

inductive Decision where
  | commit
  | abort
  deriving DecidableEq, Repr

inductive Action where
  | begin (txn : String) (ts : Int)
  | read (txn cell key : String)
  | readOk (txn cell key value : String)
  | write (txn cell key : String)
  | prepare (txn cell : String) (pts : Int)
  | vote (txn cell : String) (yes : Bool)
  | decide (txn : String) (decision : Decision) (cts : Int)
  | apply (txn cell : String)
  | abort (txn cell : String)
  | acquire (owner : String) (ok : Bool)
  | release (owner : String)
  | park (txn reason : String)
  | wake (txn : String)
  | recover
  | crash
  deriving DecidableEq, Repr

structure Event where
  seq : Nat
  epoch : Nat
  action : Action
  deriving DecidableEq, Repr

structure State where
  epoch : Nat
  begun : List (String × Int)
  prepared : List (String × String × Int)
  decisions : List (String × Decision × Int)
  applied : List (String × String)
  held : List String
  parked : List String
  deriving Repr

def init : State :=
  { epoch := 0, begun := [], prepared := [], decisions := [],
    applied := [], held := [], parked := [] }

def lookupInt (txn : String) : List (String × Int) → Option Int
  | [] => none
  | (t, v) :: rest => if t = txn then some v else lookupInt txn rest

def begunAt? (s : State) (txn : String) : Option Int :=
  lookupInt txn s.begun

def lookupDecision (txn : String) :
    List (String × Decision × Int) → Option (Decision × Int)
  | [] => none
  | (t, d, c) :: rest =>
      if t = txn then some (d, c) else lookupDecision txn rest

def decisionAt? (s : State) (txn : String) : Option (Decision × Int) :=
  lookupDecision txn s.decisions

def lookupPrepared (txn cell : String) :
    List (String × String × Int) → Option Int
  | [] => none
  | (t, c, p) :: rest =>
      if t = txn ∧ c = cell then some p else lookupPrepared txn cell rest

def preparedAt? (s : State) (txn cell : String) : Option Int :=
  lookupPrepared txn cell s.prepared

def preparedPtsFor (s : State) (txn : String) : List Int :=
  s.prepared.filterMap (fun r =>
    if r.1 = txn then some r.2.2 else none)

def allPtsBelow (s : State) (txn : String) (cts : Int) : Bool :=
  (preparedPtsFor s txn).all (fun p => decide (p < cts))

def barrierBlocked (s : State) (reader cell : String) (r : Int) : Bool :=
  s.prepared.any (fun p =>
    decide (p.1 ≠ reader) && decide (p.2.1 = cell) && decide (p.2.2 < r) &&
      (decisionAt? s p.1).isNone)

def stepBody (s : State) (e : Event) : Option State :=
  match e.action with
  | .recover => none
  | .crash =>
      if e.epoch = s.epoch then some { s with held := [], parked := [] } else none
  | .begin txn ts =>
      if (begunAt? s txn).isSome then none
      else if ts < 0 then none
      else some { s with begun := (txn, ts) :: s.begun }
  | .read _ _ _ => some s
  | .readOk txn cell _ _ =>
      match begunAt? s txn with
      | none => some s
      | some r => if barrierBlocked s txn cell r then none else some s
  | .write _ _ _ => some s
  | .prepare txn cell pts =>
      if decide (e.epoch = s.epoch) && (begunAt? s txn).isSome &&
         (decisionAt? s txn).isNone && (preparedAt? s txn cell).isNone &&
         decide (0 ≤ pts) then
        some { s with prepared := (txn, cell, pts) :: s.prepared }
      else none
  | .vote _ _ _ => some s
  | .decide txn d cts =>
      if decide (e.epoch = s.epoch) && (begunAt? s txn).isSome &&
         (decisionAt? s txn).isNone &&
         (d == Decision.abort || allPtsBelow s txn cts) then
        some { s with decisions := (txn, d, cts) :: s.decisions }
      else none
  | .apply txn cell =>
      match decisionAt? s txn with
      | some (Decision.commit, cts) =>
          match preparedAt? s txn cell with
          | some pts =>
              if decide (e.epoch = s.epoch) && decide (pts < cts) &&
                 s.applied.all (fun p => decide (¬ (p.1 = txn ∧ p.2 = cell))) then
                some { s with applied := (txn, cell) :: s.applied }
              else none
          | none => none
      | _ => none
  | .abort txn cell =>
      if decide (e.epoch = s.epoch) && (begunAt? s txn).isSome then
        match decisionAt? s txn with
        | some (Decision.commit, _) => none
        | some (Decision.abort, _) =>
            some { s with prepared := s.prepared.filter (fun p =>
              decide (¬ (p.1 = txn ∧ p.2.1 = cell))) }
        | none =>
            let decisions := (txn, Decision.abort, -1) :: s.decisions
            let prepared := s.prepared.filter (fun p =>
              decide (¬ (p.1 = txn ∧ p.2.1 = cell)))
            some { { s with decisions := decisions } with prepared := prepared }
      else none
  | .acquire owner ok =>
      if ok then
        (if s.held.elem owner then some s else some { s with held := owner :: s.held })
      else some s
  | .release owner =>
      if s.held.elem owner then
        some { s with held := s.held.filter (fun o => decide (o ≠ owner)) }
      else none
  | .park t _ =>
      if s.held.elem t then none else some { s with parked := t :: s.parked }
  | .wake txn =>
      some { s with parked := s.parked.filter (fun t => decide (t ≠ txn)) }

def step (s : State) (e : Event) : Option State :=
  match e.action with
  | .recover =>
      if e.epoch = s.epoch + 1 then some { s with epoch := e.epoch } else none
  | _ =>
      if e.epoch ≤ s.epoch then stepBody s e else none

def seqOkAux : Nat → List Event → Bool
  | _, [] => true
  | n, e :: es => (e.seq == n) && seqOkAux (n + 1) es

def runAux : State → List Event → Option State
  | s, [] => some s
  | s, e :: es =>
      match step s e with
      | none => none
      | some s' => runAux s' es

def run : State → List Event → Option State := runAux

def check (trace : List Event) : Bool :=
  seqOkAux 1 trace && (runAux init trace).isSome

def nth? {α : Type} : List α → Nat → Option α
  | [], _ => none
  | a :: _, 0 => some a
  | _ :: as, n + 1 => nth? as n

def At (trace : List Event) (i : Nat) (a : Action) : Prop :=
  ∃ e, nth? trace i = some e ∧ e.action = a

def Before (trace : List Event) (i : Nat) (a : Action) : Prop :=
  ∃ j, j < i ∧ At trace j a

def Has (trace : List Event) (a : Action) : Prop := ∃ i, At trace i a

def Decides (trace : List Event) (txn : String) : List (Decision × Int) :=
  trace.filterMap (fun e =>
    match e.action with
    | .decide t d c => if t = txn then some (d, c) else none
    | _ => none)

def IsMutation : Action → Prop
  | .prepare _ _ _ => True
  | .decide _ _ _ => True
  | .apply _ _ => True
  | .abort _ _ => True
  | _ => False

def readTsAt (trace : List Event) (i : Nat) (txn : String) : Option Int :=
  ((trace.take i).filterMap (fun e =>
    match e.action with
    | .begin t ts => if t = txn then some ts else none
    | _ => none)).reverse.head?

def ResolvedBefore (trace : List Event) (i : Nat) (txn : String) : Prop :=
  (∃ d c, Before trace i (.decide txn d c)) ∨
  (∃ cell, Before trace i (.abort txn cell))

def epochAt (trace : List Event) (i : Nat) : Nat :=
  match run init (trace.take i) with
  | some s => s.epoch
  | none => 0

def finalState (trace : List Event) : State := (run init trace).getD init

def Complete (trace : List Event) : Prop :=
  (finalState trace).parked = [] ∧
  ∀ txn cell pts, (txn, cell, pts) ∈ (finalState trace).prepared →
    ∃ d c, (txn, d, c) ∈ (finalState trace).decisions

def CompleteWithin (B : Nat) (trace : List Event) : Prop :=
  trace.length ≤ B ∧ Complete trace

def ResolutionSignal (trace : List Event) (txn : String) : Prop :=
  ∃ cell pts, Has trace (.prepare txn cell pts)

def Resolved (trace : List Event) (txn : String) : Prop :=
  (∃ d c, Has trace (.decide txn d c)) ∨
  (∃ cell, Has trace (.abort txn cell))

def SeqOk (trace : List Event) : Prop :=
  ∀ i e, nth? trace i = some e → e.seq = i + 1

inductive Run : State → List Event → State → Prop where
  | nil (s : State) : Run s [] s
  | cons {s s' : State} {e : Event} {es : List Event} {s'' : State} :
      step s e = some s' → Run s' es s'' → Run s (e :: es) s''

/-! ## Lookups and membership -/

/-- Constructive decidable list membership from decidable equality. The core
instance needs `LawfulBEq`, which `String` does not provide, so this keeps
membership decisions free of classical choice. -/
instance decidableMemOfDecidableEq {α : Type} [DecidableEq α] (a : α) (l : List α) :
    Decidable (a ∈ l) :=
  match l with
  | [] => isFalse (fun h => nomatch h)
  | b :: bs =>
      match (inferInstance : Decidable (a = b)) with
      | isTrue h => isTrue (by rw [h]; exact List.mem_cons_self)
      | isFalse h =>
          match decidableMemOfDecidableEq a bs with
          | isTrue h2 => isTrue (List.mem_cons_of_mem b h2)
          | isFalse h2 =>
              isFalse (by
                intro hx
                rcases List.mem_cons.mp hx with hx | hx
                · exact h hx
                · exact h2 hx)



theorem option_eq_none_or_some {α : Type} (o : Option α) :
    o = none ∨ ∃ a, o = some a := by
  cases o with
  | none => exact Or.inl rfl
  | some a => exact Or.inr ⟨a, rfl⟩

theorem lookupInt_some_of_mem {txn : String} {v : Int} {l : List (String × Int)}
    (h : (txn, v) ∈ l) : ∃ w, lookupInt txn l = some w := by
  induction l with
  | nil => cases h
  | cons hd tl ih =>
      obtain ⟨a, b⟩ := hd
      rw [List.mem_cons] at h
      rcases h with h | h
      · obtain ⟨rfl, rfl⟩ := Prod.mk.inj h
        exact ⟨v, by simp [lookupInt]⟩
      · obtain ⟨w, hw⟩ := ih h
        by_cases hh : a = txn
        · exact ⟨b, by simp [lookupInt, hh]⟩
        · exact ⟨w, by simp [lookupInt, hh, hw]⟩

theorem lookupInt_isSome_of_mem {txn : String} {v : Int} {l : List (String × Int)}
    (h : (txn, v) ∈ l) : (lookupInt txn l).isSome = true := by
  obtain ⟨w, hw⟩ := lookupInt_some_of_mem h
  simp [hw]

theorem mem_of_lookupInt_some {txn : String} {l : List (String × Int)} {w : Int}
    (h : lookupInt txn l = some w) : (txn, w) ∈ l := by
  induction l with
  | nil => simp [lookupInt] at h
  | cons hd tl ih =>
      obtain ⟨a, b⟩ := hd
      simp only [lookupInt] at h
      by_cases hh : a = txn
      · rw [if_pos hh] at h
        injection h with hb
        subst hb
        subst hh
        simp
      · rw [if_neg hh] at h
        exact List.mem_cons_of_mem _ (ih h)

theorem lookupDecision_mem_of_some {txn : String} {l : List (String × Decision × Int)}
    {d : Decision} {c : Int} (h : lookupDecision txn l = some (d, c)) :
    (txn, d, c) ∈ l := by
  induction l with
  | nil => simp [lookupDecision] at h
  | cons hd tl ih =>
      obtain ⟨a, d0, c0⟩ := hd
      simp only [lookupDecision] at h
      by_cases hh : a = txn
      · rw [if_pos hh] at h
        injection h with hdc
        injection hdc with hd' hc'
        subst hd'
        subst hc'
        subst hh
        simp
      · rw [if_neg hh] at h
        exact List.mem_cons_of_mem _ (ih h)

theorem lookupDecision_isSome_of_mem {txn : String} {d : Decision} {c : Int}
    {l : List (String × Decision × Int)} (h : (txn, d, c) ∈ l) :
    ∃ v, lookupDecision txn l = some v := by
  induction l with
  | nil => cases h
  | cons hd tl ih =>
      obtain ⟨a, d0, c0⟩ := hd
      rw [List.mem_cons] at h
      rcases h with h | h
      · obtain ⟨h1, h2⟩ := Prod.mk.inj h
        obtain ⟨hd, hc⟩ := Prod.mk.inj h2
        subst h1
        subst hd
        subst hc
        exact ⟨(d, c), by simp [lookupDecision]⟩
      · obtain ⟨v, hv⟩ := ih h
        by_cases hh : a = txn
        · exact ⟨(d0, c0), by simp [lookupDecision, hh]⟩
        · exact ⟨v, by simp [lookupDecision, hh, hv]⟩

theorem lookupPrepared_mem_of_some {txn cell : String} {l : List (String × String × Int)}
    {p : Int} (h : lookupPrepared txn cell l = some p) :
    (txn, cell, p) ∈ l := by
  induction l with
  | nil => simp [lookupPrepared] at h
  | cons hd tl ih =>
      obtain ⟨a, b, p0⟩ := hd
      simp only [lookupPrepared] at h
      by_cases hh : a = txn ∧ b = cell
      · rw [if_pos hh] at h
        injection h with hp
        subst hp
        obtain ⟨h1, h2⟩ := hh
        subst h1
        subst h2
        simp
      · rw [if_neg hh] at h
        exact List.mem_cons_of_mem _ (ih h)

theorem lookupPrepared_isSome_of_mem {txn cell : String} {p : Int}
    {l : List (String × String × Int)} (h : (txn, cell, p) ∈ l) :
    ∃ q, lookupPrepared txn cell l = some q := by
  induction l with
  | nil => cases h
  | cons hd tl ih =>
      obtain ⟨a, b, p0⟩ := hd
      rw [List.mem_cons] at h
      rcases h with h | h
      · obtain ⟨h1, h2⟩ := Prod.mk.inj h
        obtain ⟨hb, hp⟩ := Prod.mk.inj h2
        subst h1
        subst hb
        subst hp
        exact ⟨p, by simp [lookupPrepared]⟩
      · obtain ⟨q, hq⟩ := ih h
        by_cases hh : a = txn ∧ b = cell
        · exact ⟨p0, by simp [lookupPrepared, hh]⟩
        · exact ⟨q, by simp [lookupPrepared, hh, hq]⟩

theorem decisionAt?_some_of_mem {s : State} {txn : String} {d : Decision} {c : Int}
    (h : (txn, d, c) ∈ s.decisions) : ∃ v, decisionAt? s txn = some v :=
  lookupDecision_isSome_of_mem h

theorem preparedAt?_some_of_mem {s : State} {txn cell : String} {p : Int}
    (h : (txn, cell, p) ∈ s.prepared) : ∃ q, preparedAt? s txn cell = some q :=
  lookupPrepared_isSome_of_mem h

/-! ## Step result shapes -/

theorem step_recover_eq {s s' : State} {q ep : Nat}
    (h : step s ⟨q, ep, .recover⟩ = some s') :
    s' = { s with epoch := ep } ∧ ep = s.epoch + 1 := by
  simp only [step] at h
  by_cases h1 : ep = s.epoch + 1
  · rw [if_pos h1] at h
    refine ⟨?_, h1⟩
    cases h
    rfl
  · rw [if_neg h1] at h
    simp at h

theorem step_crash_eq {s s' : State} {q ep : Nat}
    (h : step s ⟨q, ep, .crash⟩ = some s') :
    s' = { s with held := [], parked := [] } := by
  simp only [step, stepBody] at h
  by_cases h1 : ep ≤ s.epoch
  · rw [if_pos h1] at h
    by_cases h2 : ep = s.epoch
    · rw [if_pos h2] at h
      cases h
      rfl
    · rw [if_neg h2] at h
      simp at h
  · rw [if_neg h1] at h
    simp at h

theorem step_begin_eq {s s' : State} {q ep : Nat} {txn : String} {ts : Int}
    (h : step s ⟨q, ep, .begin txn ts⟩ = some s') :
    s' = { s with begun := (txn, ts) :: s.begun } := by
  simp only [step, stepBody] at h
  by_cases h1 : ep ≤ s.epoch
  · rw [if_pos h1] at h
    by_cases h2 : (begunAt? s txn).isSome
    · rw [if_pos h2] at h
      simp at h
    · rw [if_neg h2] at h
      by_cases h3 : ts < 0
      · rw [if_pos h3] at h
        simp at h
      · rw [if_neg h3] at h
        cases h
        rfl
  · rw [if_neg h1] at h
    simp at h

theorem step_begin_cond {s s' : State} {q ep : Nat} {txn : String} {ts : Int}
    (h : step s ⟨q, ep, .begin txn ts⟩ = some s') :
    (begunAt? s txn).isSome = false ∧ 0 ≤ ts := by
  simp only [step, stepBody] at h
  by_cases h1 : ep ≤ s.epoch
  · rw [if_pos h1] at h
    by_cases h2 : (begunAt? s txn).isSome
    · rw [if_pos h2] at h
      simp at h
    · rw [if_neg h2] at h
      by_cases h3 : ts < 0
      · rw [if_pos h3] at h
        simp at h
      · rw [if_neg h3] at h
        exact ⟨Bool.eq_false_of_ne_true h2, by omega⟩
  · rw [if_neg h1] at h
    simp at h

theorem step_read_eq {s s' : State} {q ep : Nat} {txn cell key : String}
    (h : step s ⟨q, ep, .read txn cell key⟩ = some s') : s' = s := by
  simp only [step, stepBody] at h
  by_cases h1 : ep ≤ s.epoch
  · rw [if_pos h1] at h
    cases h
    rfl
  · rw [if_neg h1] at h
    simp at h

theorem step_readOk_eq {s s' : State} {q ep : Nat}
    {txn cell key value : String}
    (h : step s ⟨q, ep, .readOk txn cell key value⟩ = some s') : s' = s := by
  simp only [step, stepBody] at h
  by_cases h1 : ep ≤ s.epoch
  · rw [if_pos h1] at h
    rcases option_eq_none_or_some (begunAt? s txn) with hb | ⟨r, hb⟩
    · simp only [hb] at h
      cases h
      rfl
    · simp only [hb] at h
      by_cases h2 : barrierBlocked s txn cell r
      · rw [if_pos h2] at h
        simp at h
      · rw [if_neg h2] at h
        cases h
        rfl
  · rw [if_neg h1] at h
    simp at h

theorem step_readOk_cond {s s' : State} {q ep : Nat}
    {txn cell key value : String}
    (h : step s ⟨q, ep, .readOk txn cell key value⟩ = some s') :
    (begunAt? s txn = none) ∨
      ∃ r, begunAt? s txn = some r ∧ barrierBlocked s txn cell r = false := by
  simp only [step, stepBody] at h
  by_cases h1 : ep ≤ s.epoch
  · rw [if_pos h1] at h
    rcases option_eq_none_or_some (begunAt? s txn) with hb | ⟨r, hb⟩
    · exact Or.inl hb
    · refine Or.inr ⟨r, hb, ?_⟩
      simp only [hb] at h
      by_cases h2 : barrierBlocked s txn cell r
      · rw [if_pos h2] at h
        simp at h
      · exact Bool.eq_false_of_ne_true h2
  · rw [if_neg h1] at h
    simp at h

theorem step_write_eq {s s' : State} {q ep : Nat} {txn cell key : String}
    (h : step s ⟨q, ep, .write txn cell key⟩ = some s') : s' = s := by
  simp only [step, stepBody] at h
  by_cases h1 : ep ≤ s.epoch
  · rw [if_pos h1] at h
    cases h
    rfl
  · rw [if_neg h1] at h
    simp at h

theorem step_prepare_eq {s s' : State} {q ep : Nat}
    {txn cell : String} {pts : Int}
    (h : step s ⟨q, ep, .prepare txn cell pts⟩ = some s') :
    s' = { s with prepared := (txn, cell, pts) :: s.prepared } := by
  simp only [step, stepBody] at h
  by_cases h1 : ep ≤ s.epoch
  · rw [if_pos h1] at h
    by_cases h2 : (decide (ep = s.epoch) && (begunAt? s txn).isSome &&
        (decisionAt? s txn).isNone && (preparedAt? s txn cell).isNone &&
        decide (0 ≤ pts)) = true
    · rw [if_pos h2] at h
      cases h
      rfl
    · rw [if_neg h2] at h
      simp at h
  · rw [if_neg h1] at h
    simp at h

theorem step_prepare_cond {s s' : State} {q ep : Nat}
    {txn cell : String} {pts : Int}
    (h : step s ⟨q, ep, .prepare txn cell pts⟩ = some s') :
    (begunAt? s txn).isSome = true ∧ (decisionAt? s txn).isNone = true ∧
      (preparedAt? s txn cell).isNone = true ∧ 0 ≤ pts ∧ ep = s.epoch := by
  simp only [step, stepBody] at h
  by_cases h1 : ep ≤ s.epoch
  · rw [if_pos h1] at h
    by_cases h2 : (decide (ep = s.epoch) && (begunAt? s txn).isSome &&
        (decisionAt? s txn).isNone && (preparedAt? s txn cell).isNone &&
        decide (0 ≤ pts)) = true
    · have hb := h2
      simp only [Bool.and_eq_true_iff, decide_eq_true_eq] at hb
      obtain ⟨⟨⟨⟨hpe, hbg⟩, hdec⟩, hpre⟩, hpts⟩ := hb
      exact ⟨hbg, hdec, hpre, hpts, hpe⟩
    · rw [if_neg h2] at h
      simp at h
  · rw [if_neg h1] at h
    simp at h

theorem step_vote_eq {s s' : State} {q ep : Nat}
    {txn cell : String} {yes : Bool}
    (h : step s ⟨q, ep, .vote txn cell yes⟩ = some s') : s' = s := by
  simp only [step, stepBody] at h
  by_cases h1 : ep ≤ s.epoch
  · rw [if_pos h1] at h
    cases h
    rfl
  · rw [if_neg h1] at h
    simp at h

theorem step_decide_eq {s s' : State} {q ep : Nat}
    {txn : String} {d : Decision} {cts : Int}
    (h : step s ⟨q, ep, .decide txn d cts⟩ = some s') :
    s' = { s with decisions := (txn, d, cts) :: s.decisions } := by
  simp only [step, stepBody] at h
  by_cases h1 : ep ≤ s.epoch
  · rw [if_pos h1] at h
    by_cases h2 : (decide (ep = s.epoch) && (begunAt? s txn).isSome &&
        (decisionAt? s txn).isNone &&
        (d == Decision.abort || allPtsBelow s txn cts)) = true
    · rw [if_pos h2] at h
      cases h
      rfl
    · rw [if_neg h2] at h
      simp at h
  · rw [if_neg h1] at h
    simp at h

theorem step_decide_cond {s s' : State} {q ep : Nat}
    {txn : String} {d : Decision} {cts : Int}
    (h : step s ⟨q, ep, .decide txn d cts⟩ = some s') :
    (begunAt? s txn).isSome = true ∧ (decisionAt? s txn).isNone = true ∧
      ep = s.epoch := by
  simp only [step, stepBody] at h
  by_cases h1 : ep ≤ s.epoch
  · rw [if_pos h1] at h
    by_cases h2 : (decide (ep = s.epoch) && (begunAt? s txn).isSome &&
        (decisionAt? s txn).isNone &&
        (d == Decision.abort || allPtsBelow s txn cts)) = true
    · have hb := h2
      simp only [Bool.and_eq_true_iff, Bool.or_eq_true_iff, decide_eq_true_eq] at hb
      obtain ⟨⟨⟨hpe, hbg⟩, hdec⟩, _⟩ := hb
      exact ⟨hbg, hdec, hpe⟩
    · rw [if_neg h2] at h
      simp at h
  · rw [if_neg h1] at h
    simp at h

theorem step_apply_eq {s s' : State} {q ep : Nat} {txn cell : String}
    (h : step s ⟨q, ep, .apply txn cell⟩ = some s') :
    s' = { s with applied := (txn, cell) :: s.applied } := by
  simp only [step, stepBody] at h
  by_cases h1 : ep ≤ s.epoch
  · rw [if_pos h1] at h
    cases hd : decisionAt? s txn with
    | none =>
        simp only [hd] at h
        simp at h
    | some v =>
        obtain ⟨d, cts⟩ := v
        cases d with
        | abort =>
            simp only [hd] at h
            simp at h
        | commit =>
            simp only [hd] at h
            cases hp : preparedAt? s txn cell with
            | none =>
                simp only [hp] at h
                simp at h
            | some pts =>
                simp only [hp] at h
                by_cases h2 : (decide (ep = s.epoch) && decide (pts < cts) &&
                    s.applied.all (fun p => decide (¬ (p.1 = txn ∧ p.2 = cell)))) = true
                · rw [if_pos h2] at h
                  cases h
                  rfl
                · rw [if_neg h2] at h
                  simp at h
  · rw [if_neg h1] at h
    simp at h

theorem step_apply_cond {s s' : State} {q ep : Nat} {txn cell : String}
    (h : step s ⟨q, ep, .apply txn cell⟩ = some s') :
    ∃ cts pts, decisionAt? s txn = some (Decision.commit, cts) ∧
      preparedAt? s txn cell = some pts ∧ ep = s.epoch ∧ pts < cts ∧
      s.applied.all (fun p => decide (¬ (p.1 = txn ∧ p.2 = cell))) = true := by
  simp only [step, stepBody] at h
  by_cases h1 : ep ≤ s.epoch
  · rw [if_pos h1] at h
    rcases option_eq_none_or_some (decisionAt? s txn) with hd | ⟨v, hd⟩
    · simp only [hd] at h
      simp at h
    · obtain ⟨d, cts⟩ := v
      cases d with
      | abort =>
          simp only [hd] at h
          simp at h
      | commit =>
          simp only [hd] at h
          rcases option_eq_none_or_some (preparedAt? s txn cell) with hp | ⟨pts, hp⟩
          · simp only [hp] at h
            simp at h
          · simp only [hp] at h
            by_cases h2 : (decide (ep = s.epoch) && decide (pts < cts) &&
                s.applied.all (fun p => decide (¬ (p.1 = txn ∧ p.2 = cell)))) = true
            · have hb := h2
              simp only [Bool.and_eq_true_iff, decide_eq_true_eq] at hb
              obtain ⟨⟨hpe, hlt⟩, hall⟩ := hb
              exact ⟨cts, pts, hd, hp, hpe, hlt, hall⟩
            · rw [if_neg h2] at h
              simp at h
  · rw [if_neg h1] at h
    simp at h

theorem step_abort_eq {s s' : State} {q ep : Nat} {txn cell : String}
    (h : step s ⟨q, ep, .abort txn cell⟩ = some s') :
    (s' = { s with prepared := s.prepared.filter (fun p => decide (¬ (p.1 = txn ∧ p.2.1 = cell))) }) ∨
      (s' = { { s with decisions := ((txn, Decision.abort, -1) :: s.decisions) } with
              prepared := s.prepared.filter (fun p => decide (¬ (p.1 = txn ∧ p.2.1 = cell))) }) := by
  simp only [step, stepBody] at h
  by_cases h1 : ep ≤ s.epoch
  · rw [if_pos h1] at h
    by_cases h2 : (decide (ep = s.epoch) && (begunAt? s txn).isSome) = true
    · rw [if_pos h2] at h
      cases hd : decisionAt? s txn with
      | none =>
          simp only [hd] at h
          cases h
          exact Or.inr rfl
      | some v =>
          obtain ⟨d, cts⟩ := v
          cases d with
          | commit =>
              simp only [hd] at h
              simp at h
          | abort =>
              simp only [hd] at h
              cases h
              exact Or.inl rfl
    · rw [if_neg h2] at h
      simp at h
  · rw [if_neg h1] at h
    simp at h

theorem step_abort_cond {s s' : State} {q ep : Nat} {txn cell : String}
    (h : step s ⟨q, ep, .abort txn cell⟩ = some s') :
    (begunAt? s txn).isSome = true ∧ ep = s.epoch := by
  simp only [step, stepBody] at h
  by_cases h1 : ep ≤ s.epoch
  · rw [if_pos h1] at h
    by_cases h2 : (decide (ep = s.epoch) && (begunAt? s txn).isSome) = true
    · have hb := h2
      simp only [Bool.and_eq_true_iff, decide_eq_true_eq] at hb
      exact ⟨hb.2, hb.1⟩
    · rw [if_neg h2] at h
      simp at h
  · rw [if_neg h1] at h
    simp at h

theorem step_acquire_eq {s s' : State} {q ep : Nat}
    {owner : String} {ok : Bool}
    (h : step s ⟨q, ep, .acquire owner ok⟩ = some s') :
    s' = s ∨ s' = { s with held := owner :: s.held } := by
  simp only [step, stepBody] at h
  by_cases h1 : ep ≤ s.epoch
  · rw [if_pos h1] at h
    cases ok with
    | false =>
        simp at h
        cases h
        exact Or.inl rfl
    | true =>
        by_cases h2 : s.held.elem owner
        · rw [if_pos h2] at h
          cases h
          exact Or.inl rfl
        · rw [if_neg h2] at h
          cases h
          exact Or.inr rfl
  · rw [if_neg h1] at h
    simp at h

theorem step_release_eq {s s' : State} {q ep : Nat} {owner : String}
    (h : step s ⟨q, ep, .release owner⟩ = some s') :
    s' = { s with held := s.held.filter (fun o => decide (o ≠ owner)) } := by
  simp only [step, stepBody] at h
  by_cases h1 : ep ≤ s.epoch
  · rw [if_pos h1] at h
    by_cases h2 : s.held.elem owner
    · rw [if_pos h2] at h
      cases h
      rfl
    · rw [if_neg h2] at h
      simp at h
  · rw [if_neg h1] at h
    simp at h

theorem step_park_eq {s s' : State} {q ep : Nat} {txn reason : String}
    (h : step s ⟨q, ep, .park txn reason⟩ = some s') :
    s' = { s with parked := txn :: s.parked } := by
  simp only [step, stepBody] at h
  by_cases h1 : ep ≤ s.epoch
  · rw [if_pos h1] at h
    by_cases h2 : s.held.elem txn
    · rw [if_pos h2] at h
      simp at h
    · rw [if_neg h2] at h
      cases h
      rfl
  · rw [if_neg h1] at h
    simp at h

theorem step_wake_eq {s s' : State} {q ep : Nat} {txn : String}
    (h : step s ⟨q, ep, .wake txn⟩ = some s') :
    s' = { s with parked := s.parked.filter (fun t => decide (t ≠ txn)) } := by
  simp only [step, stepBody] at h
  by_cases h1 : ep ≤ s.epoch
  · rw [if_pos h1] at h
    cases h
    rfl
  · rw [if_neg h1] at h
    simp at h

/-! ## Step membership and persistence -/

theorem step_begun_mem_or {s s' : State} {e : Event} (h : step s e = some s')
    {txn : String} {ts : Int} (hx : (txn, ts) ∈ s'.begun) :
    (txn, ts) ∈ s.begun ∨ e.action = .begin txn ts := by
  cases e with
  | mk q ep act =>
  cases act with
  | begin t ts0 =>
      rw [step_begin_eq h] at hx
      change (txn, ts) ∈ ((t, ts0) :: s.begun) at hx
      rw [List.mem_cons] at hx
      rcases hx with hx | hx
      · right
        injection hx with h1 h2
        rw [h1, h2]
      · left; exact hx
  | recover => rw [(step_recover_eq h).1] at hx; left; exact hx
  | crash => rw [step_crash_eq h] at hx; left; exact hx
  | read t c k => rw [step_read_eq h] at hx; left; exact hx
  | readOk t c k v => rw [step_readOk_eq h] at hx; left; exact hx
  | write t c k => rw [step_write_eq h] at hx; left; exact hx
  | prepare t c p => rw [step_prepare_eq h] at hx; left; exact hx
  | vote t c y => rw [step_vote_eq h] at hx; left; exact hx
  | decide t d c => rw [step_decide_eq h] at hx; left; exact hx
  | apply t c => rw [step_apply_eq h] at hx; left; exact hx
  | abort t c =>
      rcases step_abort_eq h with h' | h'
      · rw [h'] at hx; left; exact hx
      · rw [h'] at hx; left; exact hx
  | acquire o ok =>
      rcases step_acquire_eq h with h' | h'
      · rw [h'] at hx; left; exact hx
      · rw [h'] at hx; left; exact hx
  | release o => rw [step_release_eq h] at hx; left; exact hx
  | park t r => rw [step_park_eq h] at hx; left; exact hx
  | wake t => rw [step_wake_eq h] at hx; left; exact hx

theorem step_prepared_mem_or {s s' : State} {e : Event} (h : step s e = some s')
    {txn cell : String} {pts : Int} (hx : (txn, cell, pts) ∈ s'.prepared) :
    (txn, cell, pts) ∈ s.prepared ∨ e.action = .prepare txn cell pts := by
  cases e with
  | mk q ep act =>
  cases act with
  | prepare t c p =>
      rw [step_prepare_eq h] at hx
      change (txn, cell, pts) ∈ ((t, c, p) :: s.prepared) at hx
      rw [List.mem_cons] at hx
      rcases hx with hx | hx
      · right
        injection hx with h1 h2
        injection h2 with h2a h2b
        rw [h1, h2a, h2b]
      · left; exact hx
  | abort t c =>
      rcases step_abort_eq h with h' | h'
      · rw [h'] at hx
        change (txn, cell, pts) ∈ s.prepared.filter
          (fun p => decide (¬ (p.1 = t ∧ p.2.1 = c))) at hx
        rw [List.mem_filter] at hx
        left; exact hx.1
      · rw [h'] at hx
        change (txn, cell, pts) ∈ s.prepared.filter
          (fun p => decide (¬ (p.1 = t ∧ p.2.1 = c))) at hx
        rw [List.mem_filter] at hx
        left; exact hx.1
  | recover => rw [(step_recover_eq h).1] at hx; left; exact hx
  | crash => rw [step_crash_eq h] at hx; left; exact hx
  | begin t ts => rw [step_begin_eq h] at hx; left; exact hx
  | read t c k => rw [step_read_eq h] at hx; left; exact hx
  | readOk t c k v => rw [step_readOk_eq h] at hx; left; exact hx
  | write t c k => rw [step_write_eq h] at hx; left; exact hx
  | vote t c y => rw [step_vote_eq h] at hx; left; exact hx
  | decide t d c => rw [step_decide_eq h] at hx; left; exact hx
  | apply t c => rw [step_apply_eq h] at hx; left; exact hx
  | acquire o ok =>
      rcases step_acquire_eq h with h' | h'
      · rw [h'] at hx; left; exact hx
      · rw [h'] at hx; left; exact hx
  | release o => rw [step_release_eq h] at hx; left; exact hx
  | park t r => rw [step_park_eq h] at hx; left; exact hx
  | wake t => rw [step_wake_eq h] at hx; left; exact hx

theorem step_decisions_mem_or {s s' : State} {e : Event} (h : step s e = some s')
    {txn : String} {d : Decision} {c : Int} (hx : (txn, d, c) ∈ s'.decisions) :
    (txn, d, c) ∈ s.decisions ∨ e.action = .decide txn d c ∨
      ∃ cell, e.action = .abort txn cell ∧ d = Decision.abort ∧ c = -1 := by
  cases e with
  | mk q ep act =>
  cases act with
  | decide t d0 c0 =>
      rw [step_decide_eq h] at hx
      change (txn, d, c) ∈ ((t, d0, c0) :: s.decisions) at hx
      rw [List.mem_cons] at hx
      rcases hx with hx | hx
      · right; left
        injection hx with h1 h2
        injection h2 with h2a h2b
        rw [h1, h2a, h2b]
      · left; exact hx
  | abort t cell =>
      rcases step_abort_eq h with h' | h'
      · rw [h'] at hx; left; exact hx
      · rw [h'] at hx
        change (txn, d, c) ∈ ((t, Decision.abort, -1) :: s.decisions) at hx
        rw [List.mem_cons] at hx
        rcases hx with hx | hx
        · right; right
          injection hx with h1 h2
          injection h2 with h2a h2b
          exact ⟨cell, by rw [h1], h2a, h2b⟩
        · left; exact hx
  | recover => rw [(step_recover_eq h).1] at hx; left; exact hx
  | crash => rw [step_crash_eq h] at hx; left; exact hx
  | begin t ts => rw [step_begin_eq h] at hx; left; exact hx
  | read t c k => rw [step_read_eq h] at hx; left; exact hx
  | readOk t c k v => rw [step_readOk_eq h] at hx; left; exact hx
  | write t c k => rw [step_write_eq h] at hx; left; exact hx
  | prepare t c p => rw [step_prepare_eq h] at hx; left; exact hx
  | vote t c y => rw [step_vote_eq h] at hx; left; exact hx
  | apply t c => rw [step_apply_eq h] at hx; left; exact hx
  | acquire o ok =>
      rcases step_acquire_eq h with h' | h'
      · rw [h'] at hx; left; exact hx
      · rw [h'] at hx; left; exact hx
  | release o => rw [step_release_eq h] at hx; left; exact hx
  | park t r => rw [step_park_eq h] at hx; left; exact hx
  | wake t => rw [step_wake_eq h] at hx; left; exact hx

theorem step_applied_mem_or {s s' : State} {e : Event} (h : step s e = some s')
    {txn cell : String} (hx : (txn, cell) ∈ s'.applied) :
    (txn, cell) ∈ s.applied ∨ e.action = .apply txn cell := by
  cases e with
  | mk q ep act =>
  cases act with
  | apply t c =>
      rw [step_apply_eq h] at hx
      change (txn, cell) ∈ ((t, c) :: s.applied) at hx
      rw [List.mem_cons] at hx
      rcases hx with hx | hx
      · right
        injection hx with h1 h2
        rw [h1, h2]
      · left; exact hx
  | recover => rw [(step_recover_eq h).1] at hx; left; exact hx
  | crash => rw [step_crash_eq h] at hx; left; exact hx
  | begin t ts => rw [step_begin_eq h] at hx; left; exact hx
  | read t c k => rw [step_read_eq h] at hx; left; exact hx
  | readOk t c k v => rw [step_readOk_eq h] at hx; left; exact hx
  | write t c k => rw [step_write_eq h] at hx; left; exact hx
  | prepare t c p => rw [step_prepare_eq h] at hx; left; exact hx
  | vote t c y => rw [step_vote_eq h] at hx; left; exact hx
  | decide t d c => rw [step_decide_eq h] at hx; left; exact hx
  | abort t c =>
      rcases step_abort_eq h with h' | h'
      · rw [h'] at hx; left; exact hx
      · rw [h'] at hx; left; exact hx
  | acquire o ok =>
      rcases step_acquire_eq h with h' | h'
      · rw [h'] at hx; left; exact hx
      · rw [h'] at hx; left; exact hx
  | release o => rw [step_release_eq h] at hx; left; exact hx
  | park t r => rw [step_park_eq h] at hx; left; exact hx
  | wake t => rw [step_wake_eq h] at hx; left; exact hx

theorem step_begun_mem {s s' : State} {e : Event} (h : step s e = some s')
    {txn : String} {ts : Int} (hx : (txn, ts) ∈ s.begun) :
    (txn, ts) ∈ s'.begun := by
  cases e with
  | mk q ep act =>
  cases act with
  | begin t ts0 =>
      rw [step_begin_eq h]
      exact List.mem_cons_of_mem _ hx
  | recover => rw [(step_recover_eq h).1]; exact hx
  | crash => rw [step_crash_eq h]; exact hx
  | read t c k => rw [step_read_eq h]; exact hx
  | readOk t c k v => rw [step_readOk_eq h]; exact hx
  | write t c k => rw [step_write_eq h]; exact hx
  | prepare t c p => rw [step_prepare_eq h]; exact hx
  | vote t c y => rw [step_vote_eq h]; exact hx
  | decide t d c => rw [step_decide_eq h]; exact hx
  | apply t c => rw [step_apply_eq h]; exact hx
  | abort t c =>
      rcases step_abort_eq h with h' | h'
      · rw [h']; exact hx
      · rw [h']; exact hx
  | acquire o ok =>
      rcases step_acquire_eq h with h' | h'
      · rw [h']; exact hx
      · rw [h']; exact hx
  | release o => rw [step_release_eq h]; exact hx
  | park t r => rw [step_park_eq h]; exact hx
  | wake t => rw [step_wake_eq h]; exact hx

theorem step_decisions_mem {s s' : State} {e : Event} (h : step s e = some s')
    {txn : String} {d : Decision} {c : Int} (hx : (txn, d, c) ∈ s.decisions) :
    (txn, d, c) ∈ s'.decisions := by
  cases e with
  | mk q ep act =>
  cases act with
  | decide t d0 c0 =>
      rw [step_decide_eq h]
      exact List.mem_cons_of_mem _ hx
  | abort t cell =>
      rcases step_abort_eq h with h' | h'
      · rw [h']; exact hx
      · rw [h']; exact List.mem_cons_of_mem _ hx
  | recover => rw [(step_recover_eq h).1]; exact hx
  | crash => rw [step_crash_eq h]; exact hx
  | begin t ts => rw [step_begin_eq h]; exact hx
  | read t c k => rw [step_read_eq h]; exact hx
  | readOk t c k v => rw [step_readOk_eq h]; exact hx
  | write t c k => rw [step_write_eq h]; exact hx
  | prepare t c p => rw [step_prepare_eq h]; exact hx
  | vote t c y => rw [step_vote_eq h]; exact hx
  | apply t c => rw [step_apply_eq h]; exact hx
  | acquire o ok =>
      rcases step_acquire_eq h with h' | h'
      · rw [h']; exact hx
      · rw [h']; exact hx
  | release o => rw [step_release_eq h]; exact hx
  | park t r => rw [step_park_eq h]; exact hx
  | wake t => rw [step_wake_eq h]; exact hx

theorem step_applied_mem {s s' : State} {e : Event} (h : step s e = some s')
    {txn cell : String} (hx : (txn, cell) ∈ s.applied) :
    (txn, cell) ∈ s'.applied := by
  cases e with
  | mk q ep act =>
  cases act with
  | apply t c =>
      rw [step_apply_eq h]
      exact List.mem_cons_of_mem _ hx
  | recover => rw [(step_recover_eq h).1]; exact hx
  | crash => rw [step_crash_eq h]; exact hx
  | begin t ts => rw [step_begin_eq h]; exact hx
  | read t c k => rw [step_read_eq h]; exact hx
  | readOk t c k v => rw [step_readOk_eq h]; exact hx
  | write t c k => rw [step_write_eq h]; exact hx
  | prepare t c p => rw [step_prepare_eq h]; exact hx
  | vote t c y => rw [step_vote_eq h]; exact hx
  | decide t d c => rw [step_decide_eq h]; exact hx
  | abort t c =>
      rcases step_abort_eq h with h' | h'
      · rw [h']; exact hx
      · rw [h']; exact hx
  | acquire o ok =>
      rcases step_acquire_eq h with h' | h'
      · rw [h']; exact hx
      · rw [h']; exact hx
  | release o => rw [step_release_eq h]; exact hx
  | park t r => rw [step_park_eq h]; exact hx
  | wake t => rw [step_wake_eq h]; exact hx

theorem step_prepared_mem {s s' : State} {e : Event} (h : step s e = some s')
    {txn cell : String} {pts : Int} (hx : (txn, cell, pts) ∈ s.prepared)
    (hab : e.action ≠ .abort txn cell) :
    (txn, cell, pts) ∈ s'.prepared := by
  cases e with
  | mk q ep act =>
  cases act with
  | prepare t c p =>
      rw [step_prepare_eq h]
      exact List.mem_cons_of_mem _ hx
  | abort t c0 =>
      rcases step_abort_eq h with h' | h'
      · rw [h']
        rw [List.mem_filter]
        refine ⟨hx, ?_⟩
        simp only [decide_eq_true_eq]
        rintro ⟨h1, h2⟩
        exact hab (by rw [h1, h2])
      · rw [h']
        rw [List.mem_filter]
        refine ⟨hx, ?_⟩
        simp only [decide_eq_true_eq]
        rintro ⟨h1, h2⟩
        exact hab (by rw [h1, h2])
  | recover => rw [(step_recover_eq h).1]; exact hx
  | crash => rw [step_crash_eq h]; exact hx
  | begin t ts => rw [step_begin_eq h]; exact hx
  | read t c k => rw [step_read_eq h]; exact hx
  | readOk t c k v => rw [step_readOk_eq h]; exact hx
  | write t c k => rw [step_write_eq h]; exact hx
  | vote t c y => rw [step_vote_eq h]; exact hx
  | decide t d c => rw [step_decide_eq h]; exact hx
  | apply t c => rw [step_apply_eq h]; exact hx
  | acquire o ok =>
      rcases step_acquire_eq h with h' | h'
      · rw [h']; exact hx
      · rw [h']; exact hx
  | release o => rw [step_release_eq h]; exact hx
  | park t r => rw [step_park_eq h]; exact hx
  | wake t => rw [step_wake_eq h]; exact hx

theorem step_begunAt? {s s' : State} {e : Event} (h : step s e = some s')
    (txn : String) :
    begunAt? s' txn =
      (match e.action with
       | .begin t ts => if t = txn then some ts else begunAt? s txn
       | _ => begunAt? s txn) := by
  cases e with
  | mk q ep act =>
  cases act with
  | begin t ts =>
      rw [step_begin_eq h]
      by_cases ht : t = txn
      · simp [begunAt?, lookupInt, ht]
      · simp [begunAt?, lookupInt, ht]
  | recover => rw [(step_recover_eq h).1]; rfl
  | crash => rw [step_crash_eq h]; rfl
  | read t c k => rw [step_read_eq h]
  | readOk t c k v => rw [step_readOk_eq h]
  | write t c k => rw [step_write_eq h]
  | prepare t c p => rw [step_prepare_eq h]; rfl
  | vote t c y => rw [step_vote_eq h]
  | decide t d c => rw [step_decide_eq h]; rfl
  | apply t c => rw [step_apply_eq h]; rfl
  | abort t c =>
      rcases step_abort_eq h with h' | h'
      · rw [h']
        simp [begunAt?]
      · rw [h']
        simp [begunAt?]
  | acquire o ok =>
      rcases step_acquire_eq h with h' | h'
      · rw [h']
      · rw [h']
        simp [begunAt?]
  | release o => rw [step_release_eq h]; rfl
  | park t r => rw [step_park_eq h]; rfl
  | wake t => rw [step_wake_eq h]; rfl

/-! ## Runs -/

theorem runAux_nil (s : State) : runAux s [] = some s := rfl

theorem runAux_cons (s : State) (e : Event) (es : List Event) :
    runAux s (e :: es) =
      (match step s e with
       | none => none
       | some s' => runAux s' es) := rfl

theorem runAux_append_some {s s' : State} {a b : List Event}
    (h : runAux s (a ++ b) = some s') :
    ∃ sm, runAux s a = some sm ∧ runAux sm b = some s' := by
  induction a generalizing s with
  | nil => exact ⟨s, runAux_nil s, h⟩
  | cons e es ih =>
      rw [List.cons_append, runAux_cons] at h
      cases hs : step s e with
      | none => rw [hs] at h; cases h
      | some s1 =>
          rw [hs] at h
          obtain ⟨sm, h1, h2⟩ := ih h
          exact ⟨sm, by rw [runAux_cons, hs]; exact h1, h2⟩

theorem runAux_append_some' {s s' sm : State} {a b : List Event}
    (h1 : runAux s a = some sm) (h2 : runAux sm b = some s') :
    runAux s (a ++ b) = some s' := by
  induction a generalizing s with
  | nil =>
      rw [runAux_nil] at h1
      cases h1
      exact h2
  | cons e es ih =>
      rw [runAux_cons] at h1
      cases hs : step s e with
      | none => rw [hs] at h1; cases h1
      | some s1 =>
          rw [hs] at h1
          rw [List.cons_append, runAux_cons, hs]
          exact ih h1

theorem runAux_append (s : State) (a b : List Event) (s' : State) :
    runAux s (a ++ b) = some s' ↔
      ∃ sm, runAux s a = some sm ∧ runAux sm b = some s' := by
  constructor
  · exact runAux_append_some
  · rintro ⟨sm, h1, h2⟩
    exact runAux_append_some' h1 h2

theorem nth?_cons_zero {α : Type} (a : α) (as : List α) :
    nth? (a :: as) 0 = some a := rfl

theorem nth?_cons_succ {α : Type} (a : α) (as : List α) (i : Nat) :
    nth? (a :: as) (i + 1) = nth? as i := rfl

theorem nth?_take_some {α : Type} {l : List α} {i j : Nat} {a : α}
    (h : nth? (l.take i) j = some a) : j < i ∧ nth? l j = some a := by
  induction i generalizing l j with
  | zero =>
      rw [List.take_zero] at h
      cases j <;> simp [nth?] at h
  | succ i ih =>
      cases l with
      | nil => simp [nth?] at h
      | cons b bs =>
          rw [List.take_succ_cons] at h
          cases j with
          | zero =>
              rw [nth?_cons_zero] at h
              cases h
              exact ⟨Nat.zero_lt_succ i, rfl⟩
          | succ k =>
              rw [nth?_cons_succ] at h
              obtain ⟨hk, hn⟩ := ih h
              exact ⟨Nat.succ_lt_succ hk, by rw [nth?_cons_succ]; exact hn⟩

theorem runAux_nth_step {s s' : State} {trace : List Event}
    (h : runAux s trace = some s') :
    ∀ (i : Nat) (e : Event), nth? trace i = some e →
      ∃ si si1, runAux s (trace.take i) = some si ∧
        step si e = some si1 ∧ runAux s (trace.take (i + 1)) = some si1 := by
  induction trace generalizing s with
  | nil =>
      intro i e hn
      cases i <;> simp [nth?] at hn
  | cons a as ih =>
      intro i e hn
      rw [runAux_cons] at h
      cases hs : step s a with
      | none => rw [hs] at h; cases h
      | some s1 =>
          rw [hs] at h
          cases i with
          | zero =>
              rw [nth?_cons_zero] at hn
              cases hn
              refine ⟨s, s1, ?_, hs, ?_⟩
              · rw [List.take_zero, runAux_nil]
              · rw [List.take_succ_cons, List.take_zero, runAux_cons, hs]
                rfl
          | succ k =>
              rw [nth?_cons_succ] at hn
              obtain ⟨si, si1, hk, hstep, hk1⟩ := ih h k e hn
              refine ⟨si, si1, ?_, hstep, ?_⟩
              · rw [List.take_succ_cons, runAux_cons, hs]; exact hk
              · rw [List.take_succ_cons, runAux_cons, hs]; exact hk1

theorem runAux_begun_mem {s s' : State} {trace : List Event}
    (h : runAux s trace = some s') {txn : String} {ts : Int}
    (hx : (txn, ts) ∈ s.begun) : (txn, ts) ∈ s'.begun := by
  induction trace generalizing s with
  | nil =>
      rw [runAux_nil] at h
      cases h
      exact hx
  | cons e es ih =>
      rw [runAux_cons] at h
      cases hs : step s e with
      | none => rw [hs] at h; cases h
      | some s1 =>
          rw [hs] at h
          exact ih h (step_begun_mem hs hx)

theorem runAux_prepared_origin {s s' : State} {trace : List Event}
    (h : runAux s trace = some s') {txn cell : String} {pts : Int}
    (hx : (txn, cell, pts) ∈ s'.prepared) :
    (txn, cell, pts) ∈ s.prepared ∨
      ∃ j e, j < trace.length ∧ nth? trace j = some e ∧
        e.action = .prepare txn cell pts := by
  induction trace generalizing s with
  | nil =>
      rw [runAux_nil] at h
      cases h
      exact Or.inl hx
  | cons e es ih =>
      rw [runAux_cons] at h
      cases hs : step s e with
      | none => rw [hs] at h; cases h
      | some s1 =>
          rw [hs] at h
          rcases ih h with hmem | ⟨j, e', hj, hn, ha⟩
          · rcases step_prepared_mem_or hs hmem with hpre | hnew
            · exact Or.inl hpre
            · refine Or.inr ⟨0, e, ?_, nth?_cons_zero e es, hnew⟩
              show 0 < es.length + 1
              omega
          · refine Or.inr ⟨j + 1, e', ?_, ?_, ha⟩
            · show j + 1 < es.length + 1
              omega
            · rw [nth?_cons_succ]; exact hn

theorem runAux_decisions_origin {s s' : State} {trace : List Event}
    (h : runAux s trace = some s') {txn : String} {d : Decision} {c : Int}
    (hx : (txn, d, c) ∈ s'.decisions) :
    (txn, d, c) ∈ s.decisions ∨
      ∃ j e, j < trace.length ∧ nth? trace j = some e ∧
        (e.action = .decide txn d c ∨
          ∃ cell, e.action = .abort txn cell ∧ d = Decision.abort ∧ c = -1) := by
  induction trace generalizing s with
  | nil =>
      rw [runAux_nil] at h
      cases h
      exact Or.inl hx
  | cons e es ih =>
      rw [runAux_cons] at h
      cases hs : step s e with
      | none => rw [hs] at h; cases h
      | some s1 =>
          rw [hs] at h
          rcases ih h with hmem | ⟨j, e', hj, hn, ha⟩
          · rcases step_decisions_mem_or hs hmem with hpre | hnew | hnew
            · exact Or.inl hpre
            · exact Or.inr ⟨0, e, by show 0 < es.length + 1; omega,
                nth?_cons_zero e es, Or.inl hnew⟩
            · exact Or.inr ⟨0, e, by show 0 < es.length + 1; omega,
                nth?_cons_zero e es, Or.inr hnew⟩
          · refine Or.inr ⟨j + 1, e', ?_, ?_, ha⟩
            · show j + 1 < es.length + 1
              omega
            · rw [nth?_cons_succ]; exact hn

theorem runAux_applied_origin {s s' : State} {trace : List Event}
    (h : runAux s trace = some s') {txn cell : String}
    (hx : (txn, cell) ∈ s'.applied) :
    (txn, cell) ∈ s.applied ∨
      ∃ j e, j < trace.length ∧ nth? trace j = some e ∧ e.action = .apply txn cell := by
  induction trace generalizing s with
  | nil =>
      rw [runAux_nil] at h
      cases h
      exact Or.inl hx
  | cons e es ih =>
      rw [runAux_cons] at h
      cases hs : step s e with
      | none => rw [hs] at h; cases h
      | some s1 =>
          rw [hs] at h
          rcases ih h with hmem | ⟨j, e', hj, hn, ha⟩
          · rcases step_applied_mem_or hs hmem with hpre | hnew
            · exact Or.inl hpre
            · exact Or.inr ⟨0, e, by show 0 < es.length + 1; omega,
                nth?_cons_zero e es, hnew⟩
          · refine Or.inr ⟨j + 1, e', ?_, ?_, ha⟩
            · show j + 1 < es.length + 1
              omega
            · rw [nth?_cons_succ]; exact hn

theorem runAux_decisions_persist {s s' : State} {trace : List Event}
    (h : runAux s trace = some s') {txn : String} {d : Decision} {c : Int}
    (hx : (txn, d, c) ∈ s.decisions) : (txn, d, c) ∈ s'.decisions := by
  induction trace generalizing s with
  | nil =>
      rw [runAux_nil] at h
      cases h
      exact hx
  | cons e es ih =>
      rw [runAux_cons] at h
      cases hs : step s e with
      | none => rw [hs] at h; cases h
      | some s1 =>
          rw [hs] at h
          exact ih h (step_decisions_mem hs hx)

theorem runAux_applied_persist {s s' : State} {trace : List Event}
    (h : runAux s trace = some s') {txn cell : String}
    (hx : (txn, cell) ∈ s.applied) : (txn, cell) ∈ s'.applied := by
  induction trace generalizing s with
  | nil =>
      rw [runAux_nil] at h
      cases h
      exact hx
  | cons e es ih =>
      rw [runAux_cons] at h
      cases hs : step s e with
      | none => rw [hs] at h; cases h
      | some s1 =>
          rw [hs] at h
          exact ih h (step_applied_mem hs hx)

theorem runAux_prepared_persist {s s' : State} {trace : List Event}
    (h : runAux s trace = some s') {txn cell : String} {pts : Int}
    (hx : (txn, cell, pts) ∈ s.prepared)
    (hab : ∀ j e, j < trace.length → nth? trace j = some e → e.action ≠ .abort txn cell) :
    (txn, cell, pts) ∈ s'.prepared := by
  induction trace generalizing s with
  | nil =>
      rw [runAux_nil] at h
      cases h
      exact hx
  | cons e es ih =>
      rw [runAux_cons] at h
      cases hs : step s e with
      | none => rw [hs] at h; cases h
      | some s1 =>
          rw [hs] at h
          have h0 : (txn, cell, pts) ∈ s1.prepared :=
            step_prepared_mem hs hx (hab 0 e (by show 0 < es.length + 1; omega)
              (nth?_cons_zero e es))
          exact ih h h0 (fun j e' hj hn =>
            hab (j + 1) e' (by show j + 1 < es.length + 1; omega)
              (by rw [nth?_cons_succ]; exact hn))

/-! ## Read timestamps and the begun state -/

theorem runAux_eq_some_iff_Run {s s' : State} {trace : List Event} :
    runAux s trace = some s' ↔ Run s trace s' := by
  constructor
  · intro h
    induction trace generalizing s with
    | nil =>
        rw [runAux_nil] at h
        cases h
        exact Run.nil _
    | cons e es ih =>
        rw [runAux_cons] at h
        cases hs : step s e with
        | none => rw [hs] at h; cases h
        | some s1 =>
            rw [hs] at h
            exact Run.cons hs (ih h)
  · intro h
    induction h with
    | nil => exact runAux_nil _
    | cons hs _ ih =>
        rw [runAux_cons, hs]
        exact ih

theorem seqOkAux_eq_true {n : Nat} {trace : List Event}
    (h : seqOkAux n trace = true) :
    ∀ i e, nth? trace i = some e → e.seq = i + n := by
  induction trace generalizing n with
  | nil =>
      intro i e hn
      cases i <;> simp [nth?] at hn
  | cons a as ih =>
      simp only [seqOkAux, Bool.and_eq_true_iff, beq_iff_eq] at h
      obtain ⟨hseq, hrest⟩ := h
      intro i e hn
      cases i with
      | zero =>
          rw [nth?_cons_zero] at hn
          cases hn
          omega
      | succ k =>
          rw [nth?_cons_succ] at hn
          have := ih hrest k e hn
          omega

/-! ## Event-index helpers and begun origin -/

theorem mem_iff_nth? {α : Type} {l : List α} {a : α} :
    a ∈ l ↔ ∃ i, nth? l i = some a := by
  induction l with
  | nil =>
      constructor
      · intro h
        cases h
      · rintro ⟨i, hi⟩
        have hn : nth? ([] : List α) i = none := rfl
        rw [hn] at hi
        cases hi
  | cons b bs ih =>
      constructor
      · intro h
        rw [List.mem_cons] at h
        rcases h with h | h
        · subst h
          exact ⟨0, rfl⟩
        · obtain ⟨i, hi⟩ := ih.mp h
          exact ⟨i + 1, by rw [nth?_cons_succ]; exact hi⟩
      · rintro ⟨i, hi⟩
        cases i with
        | zero =>
            rw [nth?_cons_zero] at hi
            cases hi
            rw [List.mem_cons]; left; rfl
        | succ k =>
            rw [nth?_cons_succ] at hi
            rw [List.mem_cons]; right
            exact ih.mpr ⟨k, hi⟩

theorem mem_of_head?_some {α : Type} {l : List α} {a : α}
    (h : l.head? = some a) : a ∈ l := by
  cases l with
  | nil => simp [List.head?] at h
  | cons b bs =>
      rw [List.head?_cons] at h
      cases h
      exact List.mem_cons_self

theorem nth?_of_mem_take {α : Type} {l : List α} {i : Nat} {a : α}
    (h : a ∈ l.take i) : ∃ j, j < i ∧ nth? l j = some a := by
  obtain ⟨j, hj⟩ := mem_iff_nth?.mp h
  obtain ⟨hji, hn⟩ := nth?_take_some hj
  exact ⟨j, hji, hn⟩

theorem readTsAt_origin {trace : List Event} {i : Nat} {txn : String} {r : Int}
    (h : readTsAt trace i txn = some r) :
    ∃ j e, j < i ∧ nth? trace j = some e ∧ e.action = .begin txn r := by
  have hmem : r ∈ (trace.take i).filterMap
      (fun e => match e.action with
        | .begin t ts => if t = txn then some ts else none
        | _ => none) := by
    exact List.mem_reverse.mp (mem_of_head?_some h)
  obtain ⟨e, he, hfe⟩ := List.mem_filterMap.mp hmem
  obtain ⟨j, hj, hn⟩ := nth?_of_mem_take he
  cases e with
  | mk q ep act =>
  cases act with
  | begin t ts =>
      by_cases ht : t = txn
      · simp only [ht, if_pos] at hfe
        injection hfe with hrs
        refine ⟨j, ⟨q, ep, .begin t ts⟩, hj, hn, ?_⟩
        rw [ht, hrs]
      · simp only [ht, if_neg] at hfe
        cases hfe
  | _ => simp at hfe

theorem runAux_begun_origin {s s' : State} {trace : List Event}
    (h : runAux s trace = some s') {txn : String} {ts : Int}
    (hx : (txn, ts) ∈ s'.begun) :
    (txn, ts) ∈ s.begun ∨
      ∃ j e, j < trace.length ∧ nth? trace j = some e ∧ e.action = .begin txn ts := by
  induction trace generalizing s with
  | nil =>
      rw [runAux_nil] at h
      cases h
      exact Or.inl hx
  | cons e es ih =>
      rw [runAux_cons] at h
      cases hs : step s e with
      | none => rw [hs] at h; cases h
      | some s1 =>
          rw [hs] at h
          rcases ih h with hmem | ⟨j, e', hj, hn, ha⟩
          · rcases step_begun_mem_or hs hmem with hpre | hnew
            · exact Or.inl hpre
            · exact Or.inr ⟨0, e, by show 0 < es.length + 1; omega,
                nth?_cons_zero e es, hnew⟩
          · refine Or.inr ⟨j + 1, e', ?_, ?_, ha⟩
            · show j + 1 < es.length + 1
              omega
            · rw [nth?_cons_succ]; exact hn

theorem begunAt?_origin_init {trace : List Event} {i : Nat} {si : State}
    {txn : String} (h : runAux init (trace.take i) = some si) {r : Int}
    (hb : begunAt? si txn = some r) :
    ∃ j e, j < i ∧ nth? trace j = some e ∧ e.action = .begin txn r := by
  have hmem : (txn, r) ∈ si.begun := mem_of_lookupInt_some hb
  rcases runAux_begun_origin h hmem with hpre | ⟨j, e, hj, hn, ha⟩
  · exfalso
    simpa [init] using hpre
  · obtain ⟨hji, hn'⟩ := nth?_take_some hn
    exact ⟨j, e, hji, hn', ha⟩

theorem runAux_begunAt?_isSome {s s' : State} {trace : List Event}
    (h : runAux s trace = some s') {txn : String}
    (hb : (begunAt? s txn).isSome = true) : (begunAt? s' txn).isSome = true := by
  obtain ⟨v, hv⟩ := Option.isSome_iff_exists.mp hb
  exact lookupInt_isSome_of_mem (runAux_begun_mem h (mem_of_lookupInt_some hv))

theorem step_not_begin_of_begunAt? {s s' : State} {e : Event}
    (h : step s e = some s') {txn : String}
    (hb : (begunAt? s txn).isSome = true) {ts : Int} :
    e.action ≠ .begin txn ts := by
  intro he
  cases e with
  | mk q ep act =>
  cases act with
  | begin t ts0 =>
      injection he with h1 h2
      subst h1
      subst h2
      have hc := (step_begin_cond h).1
      rw [hb] at hc
      exact Bool.noConfusion hc
  | recover => cases he
  | crash => cases he
  | read t c k => cases he
  | readOk t c k v => cases he
  | write t c k => cases he
  | prepare t c p => cases he
  | vote t c y => cases he
  | decide t d c => cases he
  | apply t c => cases he
  | abort t c => cases he
  | acquire o ok => cases he
  | release o => cases he
  | park t r => cases he
  | wake t => cases he

theorem runAux_no_begin_of_begunAt? {s s' : State} {trace : List Event}
    (h : runAux s trace = some s') {txn : String}
    (hb : (begunAt? s txn).isSome = true) :
    ∀ i e, nth? trace i = some e → ∀ ts, e.action ≠ .begin txn ts := by
  induction trace generalizing s with
  | nil =>
      intro i e hn
      cases i <;> simp [nth?] at hn
  | cons e es ih =>
      rw [runAux_cons] at h
      cases hs : step s e with
      | none => rw [hs] at h; cases h
      | some s1 =>
          rw [hs] at h
          have hb1 : (begunAt? s1 txn).isSome = true := by
            obtain ⟨v, hv⟩ := Option.isSome_iff_exists.mp hb
            exact lookupInt_isSome_of_mem (step_begun_mem hs (mem_of_lookupInt_some hv))
          intro i a hn ts
          cases i with
          | zero =>
              rw [nth?_cons_zero] at hn
              cases hn
              exact step_not_begin_of_begunAt? hs hb
          | succ k =>
              exact ih h hb1 k a hn ts

theorem runAux_begin_unique {s s' : State} {trace : List Event}
    (h : runAux s trace = some s') {txn : String} :
    ∀ i j e1 e2 ts1 ts2, i < j → nth? trace i = some e1 →
      nth? trace j = some e2 → e1.action = .begin txn ts1 →
      e2.action = .begin txn ts2 → False := by
  induction trace generalizing s with
  | nil =>
      intro i j e1 e2 ts1 ts2 hij h1 h2 hb1 hb2
      cases i <;> simp [nth?] at h1
  | cons e es ih =>
      rw [runAux_cons] at h
      cases hs : step s e with
      | none => rw [hs] at h; cases h
      | some s1 =>
          rw [hs] at h
          intro i j e1 e2 ts1 ts2 hij h1 h2 hb1 hb2
          cases i with
          | zero =>
              rw [nth?_cons_zero] at h1
              cases h1
              have hb1' : (begunAt? s1 txn).isSome = true := by
                rw [step_begunAt? hs txn, hb1]
                simp
              cases j with
              | zero => omega
              | succ k =>
                  rw [nth?_cons_succ] at h2
                  exact (runAux_no_begin_of_begunAt? h hb1' k e2 h2 ts2) hb2
          | succ i' =>
              cases j with
              | zero => omega
              | succ j' =>
                  rw [nth?_cons_succ] at h1
                  rw [nth?_cons_succ] at h2
                  exact ih h i' j' e1 e2 ts1 ts2 (by omega) h1 h2 hb1 hb2

/-! ## Mutation epoch and derived run lemmas -/

theorem step_mutation_epoch {s s' : State} {e : Event} (h : step s e = some s')
    (hm : IsMutation e.action) : e.epoch = s.epoch := by
  cases e with
  | mk q ep act =>
  cases act with
  | prepare t c p => exact (step_prepare_cond h).2.2.2.2
  | decide t d cts => exact (step_decide_cond h).2.2
  | apply t c =>
      obtain ⟨cts, pts, -, -, hpe, -, -⟩ := step_apply_cond h
      exact hpe
  | abort t c => exact (step_abort_cond h).2
  | begin t ts => exact hm.elim
  | recover => exact hm.elim
  | crash => exact hm.elim
  | read t c k => exact hm.elim
  | readOk t c k v => exact hm.elim
  | write t c k => exact hm.elim
  | vote t c y => exact hm.elim
  | acquire o ok => exact hm.elim
  | release o => exact hm.elim
  | park t r => exact hm.elim
  | wake t => exact hm.elim

theorem check_some {trace : List Event} (h : check trace = true) :
    ∃ s, runAux init trace = some s := by
  have h' := h
  simp only [check, Bool.and_eq_true_iff] at h'
  exact Option.isSome_iff_exists.mp h'.2

theorem runAux_det {s s' s'' : State} {trace : List Event}
    (h1 : runAux s trace = some s') (h2 : runAux s trace = some s'') : s' = s'' := by
  rw [h1] at h2
  cases h2
  rfl

theorem take_take_of_le {α : Type} {l : List α} {i j : Nat} (h : i ≤ j) :
    (l.take j).take i = l.take i := by
  induction l generalizing i j with
  | nil => rw [List.take_nil, List.take_nil]
  | cons a as ih =>
      cases i with
      | zero => rw [List.take_zero, List.take_zero]
      | succ i =>
          cases j with
          | zero => exact absurd h (Nat.not_succ_le_zero i)
          | succ j =>
              simp only [List.take_succ_cons]
              rw [ih (Nat.succ_le_succ_iff.mp h)]

theorem runAux_take_mono {s si sj : State} {trace : List Event} {i j : Nat}
    (hi : runAux s (trace.take i) = some si)
    (hj : runAux s (trace.take j) = some sj) (hij : i ≤ j) :
    runAux si ((trace.take j).drop i) = some sj := by
  have htakei : (trace.take j).take i = trace.take i := take_take_of_le hij
  have hsplit : trace.take j = trace.take i ++ (trace.take j).drop i := by
    rw [← htakei]
    exact (List.take_append_drop i (trace.take j)).symm
  have h : runAux s (trace.take i ++ (trace.take j).drop i) = some sj := by
    rw [← hsplit]
    exact hj
  obtain ⟨sm, h1, h2⟩ := runAux_append_some h
  have hsm : sm = si := runAux_det h1 hi
  subst hsm
  exact h2

theorem nth?_drop_some {α : Type} {l : List α} {n k : Nat} {a : α}
    (h : nth? (l.drop n) k = some a) : nth? l (n + k) = some a := by
  induction l generalizing n k with
  | nil =>
      cases n <;> simp [List.drop, nth?] at h
  | cons b bs ih =>
      cases n with
      | zero =>
          simp only [List.drop] at h
          simpa using h
      | succ n =>
          simp only [List.drop] at h
          have hk := ih h
          rw [show n + 1 + k = (n + k) + 1 by omega, nth?_cons_succ]
          exact hk

theorem list_any_eq_false {α : Type} {l : List α} {p : α → Bool}
    (h : l.any p = false) : ∀ x, x ∈ l → p x = false := by
  intro x hx
  by_cases hp : p x = true
  · have hany : l.any p = true := List.any_eq_true.mpr ⟨x, hx, hp⟩
    rw [h] at hany
    exact Bool.noConfusion hany
  · exact Bool.eq_false_of_ne_true hp

/-! ## Decisions and proofs about the checker's decision rules -/

theorem step_not_decide_of_mem {s s' : State} {e : Event} (h : step s e = some s')
    {txn : String} {d : Decision} {c : Int} (hm : (txn, d, c) ∈ s.decisions) :
    ∀ d' c', e.action ≠ .decide txn d' c' := by
  intro d' c' he
  cases e with
  | mk q ep act =>
  cases act with
  | decide t d0 c0 =>
      change Action.decide t d0 c0 = Action.decide txn d' c' at he
      have hstep : step s ⟨q, ep, .decide txn d' c'⟩ = some s' := by
        rw [← he]
        exact h
      have hdec : decisionAt? s txn = none :=
        Option.isNone_iff_eq_none.mp (step_decide_cond hstep).2.1
      obtain ⟨v, hv⟩ := decisionAt?_some_of_mem hm
      rw [hdec] at hv
      cases hv
  | recover => cases he
  | crash => cases he
  | begin t ts => cases he
  | read t c k => cases he
  | readOk t c k v => cases he
  | write t c k => cases he
  | prepare t c p => cases he
  | vote t c y => cases he
  | apply t c => cases he
  | abort t c => cases he
  | acquire o ok => cases he
  | release o => cases he
  | park t r => cases he
  | wake t => cases he

theorem runAux_no_decide_of_mem {s s' : State} {trace : List Event}
    (h : runAux s trace = some s') {txn : String} {d : Decision} {c : Int}
    (hm : (txn, d, c) ∈ s.decisions) :
    ∀ i e, nth? trace i = some e → ∀ d' c', e.action ≠ .decide txn d' c' := by
  induction trace generalizing s with
  | nil =>
      intro i e hn
      cases i <;> simp [nth?] at hn
  | cons e es ih =>
      rw [runAux_cons] at h
      cases hs : step s e with
      | none => rw [hs] at h; cases h
      | some s1 =>
          rw [hs] at h
          have hm1 := step_decisions_mem hs hm
          intro i a hn d' c'
          cases i with
          | zero =>
              rw [nth?_cons_zero] at hn
              cases hn
              exact step_not_decide_of_mem hs hm d' c'
          | succ k =>
              exact ih h hm1 k a hn d' c'

theorem Decides_decide_cons {es : List Event} {txn : String} {d : Decision}
    {c : Int} {q ep : Nat} {t : String} (h : t = txn) :
    Decides (⟨q, ep, .decide t d c⟩ :: es) txn = (d, c) :: Decides es txn := by
  subst h
  simp [Decides, List.filterMap_cons]

theorem Decides_decide_cons_ne {es : List Event} {txn : String} {d : Decision}
    {c : Int} {q ep : Nat} {t : String} (h : t ≠ txn) :
    Decides (⟨q, ep, .decide t d c⟩ :: es) txn = Decides es txn := by
  simp [Decides, List.filterMap_cons, h]

theorem decides_eq_nil_of_no_decide {trace : List Event} {txn : String}
    (h : ∀ i e, nth? trace i = some e → ∀ d c, e.action ≠ .decide txn d c) :
    Decides trace txn = [] := by
  induction trace with
  | nil => rfl
  | cons e es ih =>
      have htail : ∀ i e', nth? es i = some e' → ∀ d c, e'.action ≠ .decide txn d c :=
        fun i e' hn d c => h (i + 1) e' (by rw [nth?_cons_succ]; exact hn) d c
      cases e with
      | mk q ep act =>
      cases act with
      | decide t d c =>
          by_cases ht : t = txn
          · exfalso
            have hcontra := h 0 ⟨q, ep, .decide t d c⟩ (nth?_cons_zero _ _) d c
            apply hcontra
            show Action.decide t d c = Action.decide txn d c
            rw [ht]
          · rw [Decides_decide_cons_ne (es := es) (txn := txn) (d := d) (c := c) ht]
            exact ih htail
      | recover => simpa [Decides, List.filterMap_cons] using ih htail
      | crash => simpa [Decides, List.filterMap_cons] using ih htail
      | begin t ts => simpa [Decides, List.filterMap_cons] using ih htail
      | read t c k => simpa [Decides, List.filterMap_cons] using ih htail
      | readOk t c k v => simpa [Decides, List.filterMap_cons] using ih htail
      | write t c k => simpa [Decides, List.filterMap_cons] using ih htail
      | prepare t c p => simpa [Decides, List.filterMap_cons] using ih htail
      | vote t c y => simpa [Decides, List.filterMap_cons] using ih htail
      | apply t c => simpa [Decides, List.filterMap_cons] using ih htail
      | abort t c => simpa [Decides, List.filterMap_cons] using ih htail
      | acquire o ok => simpa [Decides, List.filterMap_cons] using ih htail
      | release o => simpa [Decides, List.filterMap_cons] using ih htail
      | park t r => simpa [Decides, List.filterMap_cons] using ih htail
      | wake t => simpa [Decides, List.filterMap_cons] using ih htail

theorem runAux_decides_length {s s' : State} {trace : List Event}
    (h : runAux s trace = some s') (txn : String) :
    (Decides trace txn).length ≤ 1 := by
  induction trace generalizing s with
  | nil => simp [Decides]
  | cons e es ih =>
      rw [runAux_cons] at h
      cases hs : step s e with
      | none => rw [hs] at h; cases h
      | some s1 =>
          rw [hs] at h
          have hle := ih h
          cases e with
          | mk q ep act =>
          cases act with
          | decide t d c =>
              by_cases ht : t = txn
              · have hmem : (txn, d, c) ∈ s1.decisions := by
                  rw [step_decide_eq hs]
                  change (txn, d, c) ∈ ((t, d, c) :: s.decisions)
                  rw [List.mem_cons]
                  left
                  rw [ht]
                have hno := runAux_no_decide_of_mem h hmem
                have hnil : Decides es txn = [] :=
                  decides_eq_nil_of_no_decide (fun i e hn d' c' => hno i e hn d' c')
                rw [Decides_decide_cons (es := es) (txn := txn) (d := d) (c := c) ht, hnil]
                simp
              · rw [Decides_decide_cons_ne (es := es) (txn := txn) (d := d) (c := c) ht]
                exact hle
          | recover => simpa [Decides, List.filterMap_cons] using hle
          | crash => simpa [Decides, List.filterMap_cons] using hle
          | begin t ts => simpa [Decides, List.filterMap_cons] using hle
          | read t c k => simpa [Decides, List.filterMap_cons] using hle
          | readOk t c k v => simpa [Decides, List.filterMap_cons] using hle
          | write t c k => simpa [Decides, List.filterMap_cons] using hle
          | prepare t c p => simpa [Decides, List.filterMap_cons] using hle
          | vote t c y => simpa [Decides, List.filterMap_cons] using hle
          | apply t c => simpa [Decides, List.filterMap_cons] using hle
          | abort t c => simpa [Decides, List.filterMap_cons] using hle
          | acquire o ok => simpa [Decides, List.filterMap_cons] using hle
          | release o => simpa [Decides, List.filterMap_cons] using hle
          | park t r => simpa [Decides, List.filterMap_cons] using hle
          | wake t => simpa [Decides, List.filterMap_cons] using hle

theorem runAux_prepared_removed_abort {s s' : State} {trace : List Event}
    (h : runAux s trace = some s') {txn cell : String} {pts : Int}
    (hx : (txn, cell, pts) ∈ s.prepared)
    (hnot : (txn, cell, pts) ∉ s'.prepared) :
    ∃ j e, j < trace.length ∧ nth? trace j = some e ∧ e.action = .abort txn cell := by
  induction trace generalizing s with
  | nil =>
      rw [runAux_nil] at h
      cases h
      exact absurd hx hnot
  | cons e es ih =>
      rw [runAux_cons] at h
      cases hs : step s e with
      | none => rw [hs] at h; cases h
      | some s1 =>
          rw [hs] at h
          by_cases hmem : (txn, cell, pts) ∈ s1.prepared
          · rcases ih h hmem with ⟨j, e', hj, hn, ha⟩
            exact ⟨j + 1, e', Nat.succ_lt_succ hj,
              by rw [nth?_cons_succ]; exact hn, ha⟩
          · by_cases hab : e.action = .abort txn cell
            · exact ⟨0, e, Nat.zero_lt_succ es.length, nth?_cons_zero e es, hab⟩
            · exact absurd (step_prepared_mem hs hx hab) hmem

theorem nth?_lt {α : Type} {l : List α} {i : Nat} {a : α}
    (h : nth? l i = some a) : i < l.length := by
  induction l generalizing i with
  | nil =>
      cases i <;> simp [nth?] at h
  | cons b bs ih =>
      cases i with
      | zero => simp
      | succ k =>
          rw [nth?_cons_succ] at h
          have := ih h
          show k + 1 < bs.length + 1
          omega

theorem epochAt_eq {trace : List Event} {i : Nat} {s : State}
    (h : run init (trace.take i) = some s) : epochAt trace i = s.epoch := by
  unfold epochAt
  rw [h]


end Tessera
