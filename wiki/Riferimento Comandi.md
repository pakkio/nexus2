# Riferimento Comandi

Questa pagina descrive i comandi strutturati che possono comparire nelle conversazioni NPC.

## commands

- `anim`: animazione Nexus consentita per l'NPC.
- `face`: espressione facciale consentita.
- `lookup`: target di consultazione o oggetto informativo dell'NPC.
- `llsettext`: testo breve da mostrare sopra l'NPC tramite `llSetText`.
- `offer_teleport`: se `true`, l'NPC puo' offrire il proprio teleport.
- `teleport_to`: nome di un NPC noto verso cui inoltrare il giocatore.
- `inventory_hint`: suggerimento breve su oggetti o crediti rilevanti.
- `notecard`: notecard strutturata con `name` e `content`, solo se supportata.
- `state_change`: cambiamenti richiesti sullo stato del giocatore.

## applied_state

- `give_items`: oggetti realmente aggiunti al giocatore.
- `remove_items`: oggetti realmente rimossi dal giocatore.
- `credits_delta`: variazione crediti realmente applicata.

## sl_commands

- stringa compilata per il runtime stile Second Life / Nexus.
- puo' includere `lookup`, `llSetText`, `face`, `anim`, `teleport`, `notecard`.
- puo' aggiungere i suffissi `[OFFER_TELEPORT]` o `[TELEPORT_TO:NPC]`.
