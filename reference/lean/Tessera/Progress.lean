import Tessera.Model

namespace Tessera

theorem completed_scenario_progress (trace : List Event) (txn : String) (B : Nat)
    (hcheck : check trace = true) (hcomplete : CompleteWithin B trace)
    (hsignal : ResolutionSignal trace txn) :
  Resolved trace txn := by
  obtain ⟨sf, hrun⟩ := check_some hcheck
  obtain ⟨cell, pts, j, e, hn, ha⟩ := hsignal
  obtain ⟨sj, sj1, hstatej, hstepj, hstatej1⟩ := runAux_nth_step hrun j e hn
  have hstepj' : step sj ⟨e.seq, e.epoch, Action.prepare txn cell pts⟩ = some sj1 := by
    rw [← ha]
    exact hstepj
  have hmem1 : (txn, cell, pts) ∈ sj1.prepared := by
    rw [step_prepare_eq hstepj']
    exact List.mem_cons_self
  have hjlt : j < trace.length := nth?_lt hn
  have hlength : runAux init (trace.take trace.length) = some sf := by
    rw [List.take_length]
    exact hrun
  have hmid : runAux sj1 (trace.drop (j + 1)) = some sf := by
    simpa [List.take_length] using runAux_take_mono hstatej1 hlength (by omega)
  by_cases hmem : (txn, cell, pts) ∈ sf.prepared
  · have hfinal : finalState trace = sf := by
      unfold finalState
      rw [show run init trace = some sf from hrun]
      exact Option.getD_some
    have hmemF : (txn, cell, pts) ∈ (finalState trace).prepared := by
      rw [hfinal]
      exact hmem
    obtain ⟨d, c, hdecMem⟩ := hcomplete.2.2 txn cell pts hmemF
    have hdecMem' : (txn, d, c) ∈ sf.decisions := by
      rw [hfinal] at hdecMem
      exact hdecMem
    rcases runAux_decisions_origin hrun hdecMem' with hpre | ⟨k, e', hk, hn', hdisj⟩
    · exfalso
      simpa [init] using hpre
    · rcases hdisj with hdec' | ⟨cell', hab, hd, hc⟩
      · exact Or.inl ⟨d, c, ⟨k, ⟨e', hn', hdec'⟩⟩⟩
      · exact Or.inr ⟨cell', ⟨k, ⟨e', hn', hab⟩⟩⟩
  · rcases runAux_prepared_removed_abort hmid hmem1 hmem with ⟨k, ek, hk, hnk, hab⟩
    have hnk' : nth? trace (j + 1 + k) = some ek :=
      nth?_drop_some (l := trace) (n := j + 1) hnk
    exact Or.inr ⟨cell, ⟨j + 1 + k, ⟨ek, hnk', hab⟩⟩⟩

end Tessera
