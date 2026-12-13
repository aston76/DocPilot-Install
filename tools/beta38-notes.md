# DocPilot Windows bêta 38

- Sur le poste qui utilise Synology Drive, DocPilot récupère automatiquement les petits lots de fichiers en ligne pour contrôler leur contenu. Laissez l’application ouverte. En cas de coupure, le contrôle reprend automatiquement.
- Quand un document reste en attente, un bouton permet de compléter la fiche, de choisir le dossier ou de vérifier à nouveau la connexion. La fiche indique si la facture peut être classée ou si une copie possible doit encore être vérifiée. En cas d’attente prolongée, ouvrez Synology Drive Client et vérifiez la connexion. Pour les gros volumes, reconnectez le partage réseau de l’entreprise.
- Les journaux locaux indiquent les étapes et les actions utiles. Vous les trouverez dans le dossier `%LOCALAPPDATA%\DocPilot` sous les noms `archive.log` et `updater.log`.
- La mise à jour réutilise les fichiers identiques. Un téléchargement réduit est disponible depuis les bêtas 32 à 37 si les fichiers installés sont intacts. La bêta 26 reçoit le paquet complet.
- Une fois la bêta 38 installée, le programme de mise à jour vérifie les fichiers par lots, affiche uniquement le pourcentage et l’étape en cours, puis rouvre automatiquement DocPilot après une installation réussie. Les anciennes versions peuvent encore demander de cliquer sur OK pendant ce premier passage.
