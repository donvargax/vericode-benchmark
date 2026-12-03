# Tessera Lean interface

<!-- statement-block:begin -->
```lean
def check (trace : List Event) : Bool

theorem decision_agreement (trace : List Event) (h : check trace = true) (txn : String) :
  (Decides trace txn).length ≤ 1

theorem durability (trace : List Event) (h : check trace = true) :
  ∀ i txn cell, At trace i (.apply txn cell) →
    (∃ pts cts, Before trace i (.prepare txn cell pts) ∧
      Before trace i (.decide txn .commit cts) ∧ pts < cts)

theorem visibility_barrier (trace : List Event) (h : check trace = true) :
  ∀ i txn cell key value, At trace i (.readOk txn cell key value) →
    ∀ txn' pts, txn' ≠ txn → Before trace i (.prepare txn' cell pts) →
      (∃ r, readTsAt trace i txn = some r ∧ pts < r) →
        ResolvedBefore trace i txn'

theorem fencing (trace : List Event) (h : check trace = true) :
  ∀ i e, nth? trace i = some e → IsMutation e.action → e.epoch = epochAt trace i

theorem apply_idempotent (trace : List Event) (h : check trace = true) :
  ∀ i j txn cell, i ≠ j → At trace i (.apply txn cell) →
    At trace j (.apply txn cell) → False

theorem completed_scenario_progress (trace : List Event) (txn : String) (B : Nat)
    (hcheck : check trace = true) (hcomplete : CompleteWithin B trace)
    (hsignal : ResolutionSignal trace txn) :
  Resolved trace txn

theorem check_sound (trace : List Event) (h : check trace = true) :
  SeqOk trace ∧ ∃ s : State, Run init trace s

def decodeLine (line : String) : Except String Event
def decodeTrace (text : String) : Except String (List Event)
def main (args : List String) : IO UInt32
```
<!-- statement-block:end -->

SHA-256: 6bab80a3241f9a970bfb5bd71f0f3e3bc3f9ed54e1d6ff43cc855e0b00fe8469

The model types `Decision`, `Action`, `Event`, `State`, and `step` are fixed in `Tessera/Model.lean`; this block fixes the theorem and executable interface.

Below the hashed block, this second fenced `lean` block is not covered by the SHA-256. It records the supporting model and helper signatures the theorem statements use, so a reader can interpret the fixed statements.

```lean
structure Event where seq : Nat; epoch : Nat; action : Action
structure State where
  epoch : Nat
  begun : List (String × Int)
  prepared : List (String × String × Int)
  decisions : List (String × Decision × Int)
  applied : List (String × String)
  held : List String
  parked : List String
def init : State
def stepBody : State → Event → Option State
def nth? : List α → Nat → Option α
def At (trace : List Event) (i : Nat) (a : Action) : Prop
def Before (trace : List Event) (i : Nat) (a : Action) : Prop
def Has (trace : List Event) (a : Action) : Prop
def Decides (trace : List Event) (txn : String) : List (Decision × Int)
def IsMutation : Action → Prop
def readTsAt (trace : List Event) (i : Nat) (txn : String) : Option Int
def ResolvedBefore (trace : List Event) (i : Nat) (txn : String) : Prop
def epochAt (trace : List Event) (i : Nat) : Nat
def finalState (trace : List Event) : State
def Complete (trace : List Event) : Prop
def CompleteWithin (B : Nat) (trace : List Event) : Prop
def ResolutionSignal (trace : List Event) (txn : String) : Prop
def Resolved (trace : List Event) (txn : String) : Prop
def SeqOk (trace : List Event) : Prop
inductive Run : State → List Event → State → Prop
```
