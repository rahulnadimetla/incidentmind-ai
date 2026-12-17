# Contributing to INCIDENTMIND

Thank you for contributing to INCIDENTMIND!

## Development Principles

1. **No Fabricated Results**: Never mock or fake live Hindsight memory recall, Band AI room messages, or Groq inference outputs in production paths.
2. **Human-in-the-Loop Safety**: Always keep `requires_human_approval=True` on remediation steps and gate `HindsightService.retain_verified_resolution()` behind explicit engineer verification (`approved` or `modified`).
3. **Protect Credentials**: Never commit `.env`, API keys, UUID secrets, `.db` databases, or raw log dumps containing sensitive data.
4. **Keep Token Budgets Lean**: Respect `openai/gpt-oss-20b` rate/token limits by keeping prompts compact and bounded with `max_tokens`.

## Pull Request Checklist

1. Create a feature branch from `main`.
2. Ensure backend tests pass:
   ```powershell
   .\backend\.venv\Scripts\pytest.exe backend\tests -v
   ```
3. Ensure frontend compiles cleanly:
   ```powershell
   cd frontend
   npm run build
   ```
4. Verify `.env` and `*.db` remain excluded in `git status`.
5. Update relevant documentation in `docs/` when adding endpoints, agents, or configuration keys.
