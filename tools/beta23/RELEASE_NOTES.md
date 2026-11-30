# DocPilot beta 23 — détection des périphériques

Dans **Scanner et classer**, sélectionnez séparément le scanner et l’imprimante. Les deux choix sont enregistrés sur le poste. DocPilot actualise les listes à l’ouverture du panneau, au retour dans la fenêtre et régulièrement pendant son utilisation. Les boutons d’actualisation relancent la recherche Windows à la demande.

- Le scanner réseau affiche son adresse. Si un scanner eSCL revient sur une nouvelle adresse, DocPilot reprend la connexion quand le même certificat approuvé identifie un seul appareil. Si un nouveau certificat est nécessaire, le panneau demande de l’approuver avant de numériser.
- La liste d’imprimantes reprend les files détectées par Windows, avec leur port et l’état hors ligne quand Windows le signale. DocPilot conserve la file sélectionnée quand son port change et signale quand il faut refaire un choix.
- Un appareil absent reste identifiable par son dernier choix enregistré. Vous pouvez actualiser ou choisir un appareil détecté. Le choix de l’imprimante dans DocPilot renseigne une préférence locale. L’impression continue à utiliser les réglages habituels de Windows.

Cette mise à jour s’installe via le mécanisme intégré de DocPilot et conserve les données et les préférences du poste.
