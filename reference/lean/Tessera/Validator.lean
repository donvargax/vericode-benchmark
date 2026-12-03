import Tessera.Model

namespace Tessera

theorem check_sound (trace : List Event) (h : check trace = true) :
  SeqOk trace ∧ ∃ s : State, Run init trace s := by
  have h' := h
  simp only [check, Bool.and_eq_true_iff] at h'
  obtain ⟨hseq, hsome⟩ := h'
  constructor
  · intro i e hn
    exact seqOkAux_eq_true hseq i e hn
  · obtain ⟨sf, hsf⟩ := Option.isSome_iff_exists.mp hsome
    exact ⟨sf, runAux_eq_some_iff_Run.mp hsf⟩

end Tessera
