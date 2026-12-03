import Tessera.Model

namespace Tessera

theorem decision_agreement (trace : List Event) (h : check trace = true) (txn : String) :
  (Decides trace txn).length ≤ 1 := by
  obtain ⟨sf, hrun⟩ := check_some h
  exact runAux_decides_length hrun txn

theorem durability (trace : List Event) (h : check trace = true) :
  ∀ i txn cell, At trace i (.apply txn cell) →
    (∃ pts cts, Before trace i (.prepare txn cell pts) ∧
      Before trace i (.decide txn .commit cts) ∧ pts < cts) := by
  intro i txn cell hAt
  obtain ⟨e, hn, ha⟩ := hAt
  obtain ⟨sf, hrun⟩ := check_some h
  obtain ⟨si, si1, hstate, hstep, -⟩ := runAux_nth_step hrun i e hn
  have hstep' : step si ⟨e.seq, e.epoch, Action.apply txn cell⟩ = some si1 := by
    rw [← ha]
    exact hstep
  obtain ⟨cts, pts, hdec, hprep, -, hlt, -⟩ := step_apply_cond hstep'
  have hprepare : Before trace i (.prepare txn cell pts) := by
    have hmem : (txn, cell, pts) ∈ si.prepared := lookupPrepared_mem_of_some hprep
    rcases runAux_prepared_origin hstate hmem with hpre | ⟨j, e', hj, hn', ha'⟩
    · exfalso
      simpa [init] using hpre
    · obtain ⟨hji, hn''⟩ := nth?_take_some hn'
      exact ⟨j, hji, ⟨e', hn'', ha'⟩⟩
  have hdecide : Before trace i (.decide txn .commit cts) := by
    have hmem : (txn, Decision.commit, cts) ∈ si.decisions :=
      lookupDecision_mem_of_some hdec
    rcases runAux_decisions_origin hstate hmem with hpre | ⟨j, e', hj, hn', hdisj⟩
    · exfalso
      simpa [init] using hpre
    · obtain ⟨hji, hn''⟩ := nth?_take_some hn'
      rcases hdisj with hdec' | ⟨cell', hab, hd, hc⟩
      · exact ⟨j, hji, ⟨e', hn'', hdec'⟩⟩
      · cases hd
  exact ⟨pts, cts, hprepare, hdecide, hlt⟩

theorem visibility_barrier (trace : List Event) (h : check trace = true) :
  ∀ i txn cell key value, At trace i (.readOk txn cell key value) →
    ∀ txn' pts, txn' ≠ txn → Before trace i (.prepare txn' cell pts) →
      (∃ r, readTsAt trace i txn = some r ∧ pts < r) →
        ResolvedBefore trace i txn' := by
  intro i txn cell key value hAt txn' pts hne hprep hread
  obtain ⟨e, hn, ha⟩ := hAt
  obtain ⟨sf, hrun⟩ := check_some h
  obtain ⟨si, si1, hstate, hstep, -⟩ := runAux_nth_step hrun i e hn
  have hstep' : step si ⟨e.seq, e.epoch, Action.readOk txn cell key value⟩ = some si1 := by
    rw [← ha]
    exact hstep
  rcases step_readOk_cond hstep' with hb | ⟨r0, hb, hbar⟩
  · obtain ⟨r, hr, -⟩ := hread
    rcases readTsAt_origin hr with ⟨j, ej, hji, hnj, haj⟩
    have hsome : (begunAt? si txn).isSome = true := by
      obtain ⟨sj, sj1, hstatej, hstepj, hstatej1⟩ := runAux_nth_step hrun j ej hnj
      have hstepj' : step sj ⟨ej.seq, ej.epoch, Action.begin txn r⟩ = some sj1 := by
        rw [← haj]
        exact hstepj
      have hbsome : (begunAt? sj1 txn).isSome = true := by
        rw [step_begunAt? hstepj' txn]
        simp
      exact runAux_begunAt?_isSome (runAux_take_mono hstatej1 hstate (by omega)) hbsome
    rw [hb] at hsome
    exact Bool.noConfusion hsome
  · obtain ⟨r, hr, hlt⟩ := hread
    have hr0r : r0 = r := by
      rcases begunAt?_origin_init hstate hb with ⟨j0, e0, hj0, hn0, ha0⟩
      rcases readTsAt_origin hr with ⟨j1, e1, hj1, hn1, ha1⟩
      by_cases hltj : j1 < j0
      · exfalso
        exact runAux_begin_unique hrun j1 j0 e1 e0 r r0 hltj hn1 hn0 ha1 ha0
      · by_cases hltj2 : j0 < j1
        · exfalso
          exact runAux_begin_unique hrun j0 j1 e0 e1 r0 r hltj2 hn0 hn1 ha0 ha1
        · have hjeq : j1 = j0 := by omega
          subst hjeq
          rw [hn1] at hn0
          cases hn0
          rw [ha1] at ha0
          injection ha0 with _ hrr
          exact hrr.symm
    obtain ⟨pj, hpjlt, hAtp⟩ := hprep
    obtain ⟨ep, hnp, hap⟩ := hAtp
    obtain ⟨sp, sp1, hstatep, hstepp, hstatep1⟩ := runAux_nth_step hrun pj ep hnp
    have hstepp' : step sp ⟨ep.seq, ep.epoch, Action.prepare txn' cell pts⟩ = some sp1 := by
      rw [← hap]
      exact hstepp
    have hmemsp1 : (txn', cell, pts) ∈ sp1.prepared := by
      rw [step_prepare_eq hstepp']
      exact List.mem_cons_self
    have hmid := runAux_take_mono hstatep1 hstate (by omega)
    by_cases hmem : (txn', cell, pts) ∈ si.prepared
    · have hdecision : (decisionAt? si txn').isNone = false := by
        have hpred := list_any_eq_false hbar (txn', cell, pts) hmem
        have h1 : decide (txn' ≠ txn) = true := decide_eq_true_eq.mpr hne
        have h2 : decide (cell = cell) = true := decide_eq_true_eq.mpr rfl
        have h3 : decide (pts < r0) = true :=
          decide_eq_true_eq.mpr (by rw [hr0r]; exact hlt)
        rw [h1, h2, h3] at hpred
        simpa using hpred
      rcases option_eq_none_or_some (decisionAt? si txn') with hv | ⟨v, hv⟩
      · rw [hv] at hdecision
        exact Bool.noConfusion hdecision
      · obtain ⟨d, c⟩ := v
        have hmemD : (txn', d, c) ∈ si.decisions := lookupDecision_mem_of_some hv
        rcases runAux_decisions_origin hstate hmemD with hpre0 | ⟨j, e', hj, hn', hdisj⟩
        · exfalso
          simpa [init] using hpre0
        · obtain ⟨hji, hn''⟩ := nth?_take_some hn'
          rcases hdisj with hdec' | ⟨cell', hab, hd, hc⟩
          · exact Or.inl ⟨d, c, ⟨j, hji, ⟨e', hn'', hdec'⟩⟩⟩
          · exact Or.inr ⟨cell', ⟨j, hji, ⟨e', hn'', hab⟩⟩⟩
    · rcases runAux_prepared_removed_abort hmid hmemsp1 hmem with ⟨k, ek, hk, hnk, hab⟩
      have hnk1 : nth? (trace.take i) (pj + 1 + k) = some ek :=
        nth?_drop_some (l := trace.take i) (n := pj + 1) hnk
      obtain ⟨hki, hnki⟩ := nth?_take_some hnk1
      exact Or.inr ⟨cell, ⟨pj + 1 + k, hki, ⟨ek, hnki, hab⟩⟩⟩

theorem fencing (trace : List Event) (h : check trace = true) :
  ∀ i e, nth? trace i = some e → IsMutation e.action → e.epoch = epochAt trace i := by
  intro i e hn hm
  obtain ⟨sf, hrun⟩ := check_some h
  obtain ⟨si, si1, hstate, hstep, -⟩ := runAux_nth_step hrun i e hn
  have hep : e.epoch = si.epoch := step_mutation_epoch hstep hm
  rw [epochAt_eq hstate]
  exact hep

theorem apply_idempotent (trace : List Event) (h : check trace = true) :
  ∀ i j txn cell, i ≠ j → At trace i (.apply txn cell) →
    At trace j (.apply txn cell) → False := by
  intro i j txn cell hij hAti hAtj
  obtain ⟨ei, hni, hai⟩ := hAti
  obtain ⟨ej, hnj, haj⟩ := hAtj
  obtain ⟨sf, hrun⟩ := check_some h
  -- the earlier index
  have hcases : i < j ∨ j < i := by omega
  rcases hcases with hlt | hlt
  · obtain ⟨si, si1, hstatei, hstepi, hstatei1⟩ := runAux_nth_step hrun i ei hni
    have hstepi' : step si ⟨ei.seq, ei.epoch, Action.apply txn cell⟩ = some si1 := by
      rw [← hai]; exact hstepi
    have hmem1 : (txn, cell) ∈ si1.applied := by
      rw [step_apply_eq hstepi']
      exact List.mem_cons_self
    obtain ⟨sj, sj1, hstatej, hstepj, -⟩ := runAux_nth_step hrun j ej hnj
    have hstepj' : step sj ⟨ej.seq, ej.epoch, Action.apply txn cell⟩ = some sj1 := by
      rw [← haj]; exact hstepj
    have hmid := runAux_take_mono hstatei1 hstatej (by omega)
    have hmemj : (txn, cell) ∈ sj.applied := runAux_applied_persist hmid hmem1
    obtain ⟨cts, pts, hdec, hprep, -, -, hall⟩ := step_apply_cond hstepj'
    have hall' := List.all_eq_true.mp hall (txn, cell) hmemj
    simp at hall'
  · obtain ⟨sj, sj1, hstatej, hstepj, hstatej1⟩ := runAux_nth_step hrun j ej hnj
    have hstepj' : step sj ⟨ej.seq, ej.epoch, Action.apply txn cell⟩ = some sj1 := by
      rw [← haj]; exact hstepj
    have hmem1 : (txn, cell) ∈ sj1.applied := by
      rw [step_apply_eq hstepj']
      exact List.mem_cons_self
    obtain ⟨si, si1, hstatei, hstepi, -⟩ := runAux_nth_step hrun i ei hni
    have hstepi' : step si ⟨ei.seq, ei.epoch, Action.apply txn cell⟩ = some si1 := by
      rw [← hai]; exact hstepi
    have hmid := runAux_take_mono hstatej1 hstatei (by omega)
    have hmemi : (txn, cell) ∈ si.applied := runAux_applied_persist hmid hmem1
    obtain ⟨cts, pts, hdec, hprep, -, -, hall⟩ := step_apply_cond hstepi'
    have hall' := List.all_eq_true.mp hall (txn, cell) hmemi
    simp at hall'

end Tessera
