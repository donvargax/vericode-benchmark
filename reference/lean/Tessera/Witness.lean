import Tessera.Inv
import Tessera.Progress
import Tessera.Validator
import Tessera.Decode

namespace Tessera

/-- A small accepted trace: `T` prepares and commits at cell `c0`, applies it,
then reader `R` reads the cell after the durable decision. -/
def demoTrace : List Event :=
  [ ⟨1, 0, .begin "T" 1⟩,
    ⟨2, 0, .acquire "T" true⟩,
    ⟨3, 0, .prepare "T" "c0" 2⟩,
    ⟨4, 0, .decide "T" .commit 5⟩,
    ⟨5, 0, .apply "T" "c0"⟩,
    ⟨6, 0, .begin "R" 10⟩,
    ⟨7, 0, .readOk "R" "c0" "k" "new"⟩ ]

/-- A recovery trace: `T` commits, crashes, recovers to epoch 1, and applies
at epoch 1 after the durable decision. -/
def crashTrace : List Event :=
  [ ⟨1, 0, .begin "T" 1⟩,
    ⟨2, 0, .acquire "T" true⟩,
    ⟨3, 0, .prepare "T" "c0" 2⟩,
    ⟨4, 0, .decide "T" .commit 5⟩,
    ⟨5, 0, .crash⟩,
    ⟨6, 1, .recover⟩,
    ⟨7, 1, .acquire "T" true⟩,
    ⟨8, 1, .vote "T" "c0" true⟩,
    ⟨9, 1, .apply "T" "c0"⟩ ]

example : check demoTrace = true := by decide

example : check crashTrace = true := by decide

example : (Decides demoTrace "T").length ≤ 1 :=
  decision_agreement demoTrace (by decide) "T"

example : ∃ pts cts, Before demoTrace 4 (.prepare "T" "c0" pts) ∧
    Before demoTrace 4 (.decide "T" .commit cts) ∧ pts < cts :=
  durability demoTrace (by decide) 4 "T" "c0" ⟨_, rfl, rfl⟩

example : ResolvedBefore demoTrace 6 "T" :=
  visibility_barrier demoTrace (by decide) 6 "R" "c0" "k" "new"
    ⟨_, rfl, rfl⟩ "T" 2 (by decide) ⟨2, by decide, ⟨_, rfl, rfl⟩⟩
    ⟨10, by decide, by decide⟩

example : (⟨9, 1, .apply "T" "c0"⟩ : Event).epoch = epochAt crashTrace 8 :=
  fencing crashTrace (by decide) 8 ⟨9, 1, .apply "T" "c0"⟩ rfl (by trivial)

example : At demoTrace 4 (.apply "T" "c0") := ⟨_, rfl, rfl⟩

example : ¬ ∃ j, j ≠ 4 ∧ At demoTrace j (.apply "T" "c0") := by
  rintro ⟨j, hj, hAt⟩
  exact apply_idempotent demoTrace (by decide) 4 j "T" "c0"
    (fun h => hj h.symm) ⟨_, rfl, rfl⟩ hAt

/-- The demo trace's final reconstructed state keeps `T`'s prepared record and
its commit decision, and parks nothing. -/
theorem complete_demo : Complete demoTrace := by
  constructor
  · decide
  · intro txn cell pts hmem
    have hprep : (finalState demoTrace).prepared = [("T", "c0", 2)] := by decide
    rw [hprep] at hmem
    rcases List.mem_cons.mp hmem with hEq | hFalse
    · injection hEq with h1 h2
      injection h2 with h2a h2b
      subst h1
      subst h2a
      subst h2b
      exact ⟨Decision.commit, 5, by decide⟩
    · cases hFalse

example : CompleteWithin 20 demoTrace :=
  ⟨by decide, complete_demo⟩

example : Resolved demoTrace "T" :=
  completed_scenario_progress demoTrace "T" 20 (by decide)
    ⟨by decide, complete_demo⟩ ⟨"c0", 2, ⟨2, ⟨_, rfl, rfl⟩⟩⟩

example : SeqOk demoTrace ∧ ∃ s : State, Run init demoTrace s :=
  check_sound demoTrace (by decide)

end Tessera
