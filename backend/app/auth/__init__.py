"""Authentication and role guards (ARCH-010, ARCH-015).

Phase 2 ports only what the admin-only CorpusReview page needs: the signed
session token, role checks and the `.env` admin sign-in. Reviewer accounts
(Google / email + password), consent and registration arrive in Phase 6.
"""
