# ADR-012: Pure NumPy Vector Index Backend & Lazy Optional FAISS

- **Status:** Accepted (Phase 7 Windows Application Control Adaptation)
- **Date:** 2026-12-03
- **Context:** Starting after `2026-12-02T06:11Z`, Windows Application Control / Smart App Control on this workstation began blocking native third-party compiled binaries (`poetry.exe`, `_zstd`, `_uuid_utils.pyd`, and `_swigfaiss.pyd`) even though `.venv\Lib\site-packages\faiss\_swigfaiss.pyd` had not been modified since its original installation (`01-12-2026 23:31:38`). An eager top-level `import faiss` inside `src/healtriage/knowledge/store.py` prevented all 13 unit test modules importing `healtriage.agents` or `KnowledgeStore` from collecting.

## Decisions

1. **Pure NumPy Exact Inner-Product Index (`NumpyFlatIPIndex`):**
   - Implement `VectorIndexBackend` Protocol in `src/healtriage/knowledge/store.py` with `NumpyFlatIPIndex` computing exact inner products (`matrix @ query.T`) on L2-normalized `float32` vectors and persisting to `.npz`.
   - Return the same top-k sets and scores as `faiss.IndexFlatIP` on tested data (`np.lexsort((np.arange(n), -scores))`, descending similarity score then ascending 0-based index); note that across backends, exactly-tied scores may be ordered differently.
   - For HealTriage-QA's scale (tens to thousands of historical test failure vectors), pure NumPy exact search completes in `< 1 ms` with zero compiled binary dependency.

2. **Lazy Optional FAISS (`FaissFlatIPIndex`) & Config Selection:**
   - Wrap `faiss.IndexFlatIP` inside `FaissFlatIPIndex` with lazy `import faiss` (no module-level native load).
   - Add `vector_backend: str = "numpy"` (`HEALTRIAGE_VECTOR_BACKEND`: `numpy | auto | faiss`) in `HealTriageSettings` and `KnowledgeStore.__init__`. In `"auto"` mode, `KnowledgeStore` tries `FaissFlatIPIndex` and automatically falls back to `NumpyFlatIPIndex` on `ImportError` / `OSError`, logging the active backend (`active_vector_backend`).

3. **Zero Runtime Dependency on `poetry.exe`:**
   - Update `scripts/tasks.ps1` so `lint`, `typecheck`, `test-unit`, `test-e2e`, `test`, `benchmark`, and `explainability-report` invoke `.venv\Scripts\python.exe -m ...` directly (with `-p no:langsmith` if `langsmith` is present in an existing local env).

4. **Benchmark Provenance Transparency:**
   - Tests in `tests/unit/test_knowledge.py` assert matching scores and identical top-k sets between `NumpyFlatIPIndex` and `FaissFlatIPIndex` (allowing different ordering among exact score ties), skipping the FAISS assertion cleanly when host policy prevents loading `_swigfaiss`.
   - All benchmarks are re-run cleanly on `numpy` and compared with prior FAISS results, explicitly labeling which backend produced each table in `README.md`.
