# 0003. ASR et diarisation via Voxtral Mini Transcribe V2 (API), WhisperX en adaptateur de secours

- Statut : accepted (audio reporté après le MVP par ADR-0011 ; la décision s'appliquera à la reprise de S05)
- Date : 2026-11-25 (accepté le 2026-12-04)
- Décideur(s) : mainteneur

## Contexte
Pas de GPU ; ~9 000 min audio au MVP ; hébergement UE ; diarisation nécessaire.

## Options envisagées
1. **Voxtral API** — 0,003 $/min ⚠️, diarisation + horodatage au mot, éditeur français.
2. WhisperX + pyannote community-1 sur GPU loué — ouvert, mais CUDA à maintenir, coût horaire.
3. Parakeet TDT v3 sur CPU — lent pour le volume, pas de diarisation.

## Décision
Option 1 derrière le port `Transcriber` ; option 2 implémentée plus tard pour la reproductibilité open source.

## Conséquences
+ Coût ~27 $ une fois, zéro infra. − Dépendance fournisseur, modèle non ouvert ; validation humaine des locuteurs indispensable (chevauchements).
