---
name: practice-quiz-gen
description: Generate an interactive dark-themed single-file HTML MCQ and flashcard quiz app saved to outputs/.
version: 1.0.0
author: Indra Origo Labs
license: MIT
---

# Practice Quiz Generator

Create an interactive MCQ + flashcard quiz app in a single offline HTML file.

## Workflow
1. Load `<skill_dir>/scripts/quiz_shell.html` with `skill_view` (`file_path="scripts/quiz_shell.html"`).
2. Draft 8-15 grounded questions from the user's topic/notes as JSON items:
   `{"q": "Question?", "options": ["A", "B", "C", "D"], "answer": 0, "explain": "Why A is right."}`
3. Replace the default `window.QUIZ_DATA` array and `<title>` / heading text, then save to `outputs/<topic>_quiz.html` via `write_file`.
4. Verify JSON syntax (and check `outputs/<topic>_quiz.html` exists).
5. Offer to launch locally with `web-app-localhost` (`serve_local.py --dir outputs`).

## Guardrails
- Double-check every `answer` index (`0`-based) matches the correct option.
- Zero external CDN links so it runs fully offline.
- Save deliverable under `outputs/`.
