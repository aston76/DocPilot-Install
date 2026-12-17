# Scan Outlook de DocPilot

L’installation laisse le scan désactivé et conserve les dossiers déjà choisis.

1. Dans **Dossiers Outlook**, ouvrez les boîtes souhaitées et cochez les dossiers qui reçoivent les factures. Cochez séparément chaque sous-dossier voulu. **Voir ma sélection** permet de vérifier la liste avant de l’enregistrer. La détection des dossiers lit uniquement l’arborescence. Utilisez **Actualiser** si vous venez de déplacer un dossier.
2. Sur l’accueil, ouvrez **Horaires**. Par défaut, le scan est prévu à 8 h, 12 h et 16 h du lundi au vendredi. Le bouton **4 fois par jour** propose 8 h, 11 h, 14 h et 17 h. Les jours et les heures sont modifiables. Vous pouvez choisir de 1 à 12 heures distinctes. Enregistrer ces horaires conserve l’état du scan.
3. Sur l’accueil, choisissez **Activer** puis confirmez. Le voyant vert indique que la programmation est active. Le voyant rouge indique que le scan est désactivé ou indisponible. Pour changer de dossiers, désactivez le scan. Chaque réactivation démarre à partir de cet instant.
4. Laissez le PC éveillé avec DocPilot et Outlook classique ouverts. Le scan démarre à la minute indiquée selon l’heure du PC. Un passage manqué attend le prochain horaire prévu. Une relève commencée peut se terminer après la minute choisie. La désactivation arrête les prochains passages et les envois suivants. Un PDF déjà envoyé peut finir son traitement.
5. **Journal** présente les documents à vérifier et l’historique des passages. Le filtre **Problèmes** aide à isoler les incidents parmi les événements affichés. **Actualiser** actualise la liste des événements. Rouvrez le journal pour voir les derniers états des documents. Les corrections et classements restent consultables dans **Historique**.

## Ce que le scan traite

Le scan vérifie les PDF joints aux nouveaux mails des dossiers choisis, même si certains PDF ne sont pas des factures. Privilégiez des dossiers réservés aux factures. Il laisse les mails intacts. DocPilot peut transmettre les PDF à l’IA connectée et les classer selon les réglages habituels. Les pièces intégrées au message et les liens sont exclus. Un PDF invalide ou de plus de 25 Mo est signalé. Le traitement des autres PDF peut continuer.

Chaque relève automatique vérifie les mails reçus depuis l’activation, lus ou non, même après une synchronisation tardive. Le connecteur conserve des identifiants hachés pour éviter de recopier les pièces déjà traitées. Un PDF identique déjà accepté ou vérifié dans l’archive est ignoré. Les mails antérieurs à l’activation ne sont pas importés automatiquement. Après une interruption sans confirmation, vérifiez dans DocPilot que la facture manque avant d’importer manuellement le fichier.

Les factures sûres suivent le dossier du fournisseur puis l’année d’enregistrement. DocPilot utilise le nom du dossier reconnu, la date de facture, la devise et le total. Quand un fournisseur est nouveau, DocPilot vérifie le dossier Factures, les ressemblances de noms et les doublons avant la création. Un conflit demande une vérification. Une nouvelle lecture de l’arborescence suit chaque classement réussi.

Le journal local Outlook/journal.sqlite3 contient les horaires, les changements de sélection en nombre de dossiers, les passages, les compteurs, les noms de PDF, les numéros de document et les motifs de vérification disponibles à l’import. Il ne conserve ni le texte des messages ni celui des pièces jointes. Les empreintes et points de reprise restent dans %LOCALAPPDATA%\DocPilotOutlook. Les tests automatisés utilisent des boîtes, des pièces jointes et des envois fictifs.
