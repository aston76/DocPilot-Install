# DocPilot beta 33 — lecture de facture et contrôle

Les factures suisses comportant une section de paiement imprimée peuvent être reconnues depuis le texte natif du PDF. DocPilot exige un numéro de facture unique, une date recoupée avec la référence /S1, des parties cohérentes, deux montants de paiement identiques et un total corroboré dans le corps de la facture. Les contradictions restent à vérifier. Aucun champ n’est tiré du nom du fichier et aucune règle propre à un fournisseur n’est ajoutée.

Une autorisation ChatGPT refusée avec `invalid_grant` est signalée comme une reconnexion nécessaire, au lieu d’un HTTP 400 générique et d’un état connecté trompeur. Les identifiants sont conservés sous protection Windows. La reconnexion passe par la page officielle.

Le classement automatique conserve les contrôles de confiance, de destination et de doublon SHA-256. Un fichier déjà présent dans l’archive n’est pas enregistré une seconde fois. Cette version ne réimporte ni ne réanalyse spontanément les documents existants. Si l’utilisateur redépose explicitement une facture en attente dont la lecture IA a échoué et dont les champs sont incomplets, sa lecture est actualisée sans créer une autre entrée. Les documents déjà classés et les corrections manuelles conservent le chemin de contrôle habituel.

Validation : tests de conflits et d’authentification, import d’un PDF synthétique dans le binaire Windows sur un profil CI isolé, contrôle de la mise à jour différentielle et des données conservées. Les factures et données utilisateur ne font pas partie du paquet ni des tests GitHub.
