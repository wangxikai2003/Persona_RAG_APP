# Persona RAG Demo Flow

This document describes a quick cross-page demo path for product review.

## 1) Realtime Tab (capture and anchor)

1. Open Realtime page and click `Start Recording`.
2. Confirm top status shows session connected.
3. Type a note in the editor area, then click `Add Timestamp Note`.
4. Confirm anchor sync status changes from syncing to synced.
5. In transcript list, verify final transcript rows render even if translation is missing (fallback text is shown).

## 2) MAIDX Tab (extract and structured output)

1. Open MAIDX page and enter/confirm `DeepInfra Embedding Model`.
2. Click `Create Database` to trigger `/api/maidx/extract`.
3. Verify side-by-side area updates:
   - Left: extracted page snippets.
   - Right: structured table headers and rows.
4. Verify JSON preview is rendered below.
5. If backend fails, confirm the page shows error message and does not crash.

## 3) Knowledge Tab (graph updates and websocket stability)

1. Open Knowledge page and confirm stream status is connected.
2. Trigger new extraction from MAIDX (or keep existing backend updates running).
3. Return to Knowledge page and watch node/link increments.
4. Verify duplicate node/link events do not create repeated render items.
5. If websocket drops, confirm status shows reconnecting and eventually returns to connected.

## Demo Narrative (Realtime -> MAIDX -> Knowledge)

1. Capture discussion and anchor notes in Realtime.
2. Extract structured entities in MAIDX from uploaded document.
3. Observe new knowledge nodes appear and stay stable in Knowledge graph.
