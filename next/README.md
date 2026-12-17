# DocPilot Windows en développement

Ces sources prolongent la bêta 48. Elles ne changent pas la version distribuée par le programme de mise à jour.

- Recherche instantanée des documents par fournisseur, société, numéro, date et montant.
- [Outlook classique](ameliorations/horaires/README.md) avec sélection de dossiers, horaires, journal et contrôle des copies. La configuration fournie désactive toute lecture automatique.
- Factures en français, allemand et italien, reconnaissance des parties, dates et totaux, contrôle des doublons et création prudente des dossiers.

## Construction sous Windows

Utilisez Python 3.12.16 sur Windows et conservez les fins de ligne du dépôt. Copiez les fichiers de la distribution Windows bêta 48 d’origine dans `next/base48` en conservant le chemin de l’interface sous `web/assets`. Lancez `./build.ps1` depuis ce dossier de sources. Le script contrôle les empreintes de la base et des résultats.

Les sorties sont `ameliorations/horaires/DocPilot.exe` et `ameliorations/recherche/interface.mjs`. Le connecteur requiert Arbre.ps1, Lecture.ps1, Import.ps1 et Outlook.ps1 dans Outlook à côté de l’exécutable. Utilisez configuration.json uniquement pour une nouvelle installation. Conservez les réglages, le journal et les points de reprise existants lors des mises à jour.

Les tests PowerShell Test-*.ps1 dans ameliorations/horaires utilisent des données fictives. Les tests Python test_service.py et test_folders.py utilisent les dépendances locales de DocPilot et une base isolée. Le test du navigateur dans ameliorations/recherche utilise Chrome et Playwright avec des réponses simulées.
