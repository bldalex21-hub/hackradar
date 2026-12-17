# Fix round 2 (real-page results)

Real runs still show "medium hidden_ai_text" false positives: hidden mobile menus and carousel slides whose text is mostly also visible on the page (Fireworks nav: "Ultra-fast Buildathon Join the Buildathon Tracks and prizes ...", HackerEarth slider "01 / 08 Challenge 01 Coding agents ..."), and an HTML comment inside a chat-widget <script> that only mentions "chat widget" URLs.

1. hidden_ai_text: compute word overlap between the hidden element's words (lowercased, len>=3) and the visible page words. If >= 60% of the hidden words also appear in visible text, ignore it (count in hidden_elements_ignored). Only report as medium when the hidden text is mostly unique AND mentions AI/LLM/agent/assistant/model/bot words. Also skip hidden elements with more than 150 words unless they match a DIRECTIVE pattern (large hidden blocks are layout, not targeted notes).
2. Comments: JS line comments inside <script> are not HTML comments; only scan real <!-- --> comments outside scripts, and report them only on DIRECTIVE patterns or AI words used together with an imperative (must|should|say|tell|respond|ignore).
3. Tests: add fixtures reproducing both false positives (hidden nav duplicating visible nav that contains the word "agents"; script with "// List the URLs where you DON'T want the chat widget") and assert they are NOT reported, while demo_injection.html still yields both high findings.

Run python3 -m unittest discover -s tests -v until all pass. Do not edit SPEC.md, FIXES-*.md or NEXUS_LOG.md. Never read ../nexus-opencode.json or print keys. No network in tests.
