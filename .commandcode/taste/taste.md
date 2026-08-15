# Taste

- Communicates informally with slang, abbreviations, and emoji ("ykw make the logs visible for everyone xD") and uses loose terminology (calls the docs site "the logs"); expects the assistant to investigate and fix root causes directly rather than asking clarifying questions. Pastes raw terminal tracebacks with no explanation and relies on the assistant to diagnose. Confidence: 0.75
- Prefers services to run locally on the machine (bound to 127.0.0.1, no public domain exposure) so that programs on the same machine can use them directly, rather than being hosted on the public internet. Confidence: 0.6
- Prefers pm2 over systemd/systemctl for managing processes — explicitly requested migrating a systemd service to pm2 ("use pm2 rather than systemctl"), including pm2 startup + saved dump for reboot persistence. Confidence: 0.9
- Cares that documentation for delivered software is complete and accurate — asks whether the docs are "enough" and expects the assistant to verify docs against the actual code and flag/fix factual inaccuracies rather than just asserting they're fine. Confidence: 0.5
erify docs against the actual code and flag/fix factual inaccuracies rather than just asserting they're fine. Confidence: 0.5
