# Gestion des examens avec Odoo 20 Community

Application Odoo de préparation et de suivi des examens : référentiel pédagogique, ressources, planification, contrôle des contraintes, publication et rapports. Le dépôt contient uniquement le module personnalisé `exam_management` ; Odoo et PostgreSQL sont installés séparément.

## Fonctionnalités

- Gestion des salles, de leur capacité, de leur type et de leurs indisponibilités.
- Gestion des intervenants, de leurs disponibilités et de leurs plafonds de surveillance.
- Référentiel des matières, groupes, sessions, créneaux et examens.
- Affectation manuelle des créneaux, salles, effectifs et surveillants ; contrôle des chevauchements, capacités, disponibilités, plafonds et temps de repos.
- Proposition de planning automatique modifiable, avec bilan des examens non placés. Les affectations existantes sont conservées par défaut ; leur remplacement complet demande une confirmation.
- Validation et publication des sessions, prévisualisation des emails, déclenchement immédiat de l'envoi des notifications après publication et historique des envois.
- Rapports PDF QWeb, avec regroupement des salles, des effectifs et des surveillants par examen dans le planning global.
- Calendrier global et calendrier individuel.
- Page de consultation du planning individuel accessible par lien secret sans authentification, avec téléchargement PDF.
- Gestion de trois profils utilisateurs : Responsable, Consultation et Surveillant.
- Séparation des interfaces de définition des examens et de planification des ressources.

## Technologies et structure

- Odoo 20 Community, Python, PostgreSQL, XML et QWeb.
- Modules Odoo requis : `base`, `web`, `website` et `mail`. La dépendance `website` fournit notamment le champ `visibility` des vues dans cette version.
- Le manifeste indique la licence LGPL-3.

```text
custom_addons/exam_management/
├── __manifest__.py         Métadonnées et ordre de chargement
├── models/                 Modèles, contraintes, publication et rapports
├── wizard/                 Recherche de disponibilités et génération assistée
├── controllers/            Accès par lien individuel secret
├── security/               Groupes et droits Odoo 20
├── views/                  Formulaires, listes, recherches, calendriers et menus
├── report/                 Actions et modèles QWeb des rapports
├── data/                   Modèle d'email
├── static/description/     Icône de l'application
└── tests/                  Tests automatisés Odoo
```

## Installation

1. Installez Odoo 20 Community et PostgreSQL selon la configuration de votre environnement. Configurez une base de données de développement et un utilisateur PostgreSQL adapté.
2. Ajoutez le répertoire `custom_addons` du dépôt à `addons_path`, en conservant les répertoires d'addons standards d'Odoo. Ne copiez pas le module dans les addons standards.
3. Redémarrez Odoo, activez le mode développeur, actualisez la liste des applications et installez **Gestion des examens**. Pour une installation existante, mettez à jour le module plutôt que de le désinstaller.
4. Attribuez les rôles métier aux utilisateurs, puis configurez le fuseau horaire des sessions. Pour les PDF, configurez et vérifiez le moteur de rendu de rapports de votre installation Odoo.

Exemple de mise à jour en ligne de commande sous Windows, à adapter à votre installation et à une **base de test sauvegardée** :

```powershell
$OdooRoot = 'C:\Program Files\Odoo 20.0.20261029'
$ProjectRoot = 'C:\chemin\vers\odoo-exam-management'
$Addons = "$OdooRoot\server\odoo\addons,$ProjectRoot\custom_addons"
& "$OdooRoot\python\python.exe" "$OdooRoot\server\odoo-bin" server `
  -c "$OdooRoot\server\odoo.conf" -d 'ma_base_de_test' `
  --addons-path "$Addons" -u exam_management --stop-after-init
```

## Utilisation

1. Créez les matières, groupes, salles et intervenants ; renseignez les indisponibilités et, si nécessaire, l'utilisateur Odoo associé à chaque intervenant.
2. Créez une session, ses créneaux et ses examens. Configurez le fuseau horaire, le nombre de surveillants et le repos minimal de la session. La limite de surveillances « par période » correspond à la session.
3. Affectez les ressources manuellement ou utilisez **Générer le planning**. Examinez la proposition et son bilan avant de l'appliquer. La recherche de disponibilité tient compte des indisponibilités et des affectations simultanées ; pour les intervenants, les plafonds et le repos sont vérifiés lors de l'affectation.
4. Vérifiez le planning, prévisualisez les notifications, puis utilisez **Valider le planning** et **Publier le planning**. La publication contrôle à nouveau les contraintes, enregistre les emails dans la file native d'Odoo et déclenche leur envoi après validation de la transaction, sans attendre le traitement périodique du CRON. Après modification, revalidez puis republiez : seuls les intervenants dont le contenu individuel a changé sont notifiés.
5. Imprimez le planning global depuis la session ou le planning individuel depuis la fiche d'un intervenant. Le menu **Mes surveillances** affiche le calendrier de l'utilisateur lié.

### Profils et droits d'accès

| Profil | Droits |
|--------|--------|
| Responsable | Gestion complète des données, affectation des ressources, planification manuelle et automatique, validation, publication, rapports et historique des notifications. |
| Consultation | Consultation en lecture seule des données générales et des plannings du module. |
| Surveillant | Consultation du planning global en lecture seule et accès à ses propres surveillances, sans possibilité de modifier les données. |

Le menu **Mes surveillances** permet aux utilisateurs associés à un intervenant de consulter leurs affectations individuelles.

Les droits d'accès sont contrôlés côté serveur, en complément des restrictions appliquées aux menus et aux interfaces.

## Tests et validation

Les principales fonctionnalités ont été vérifiées manuellement
depuis l'interface Odoo :

- Gestion des salles, intervenants et examens.
- Planification manuelle et automatique.
- Détection des conflits.
- Validation et publication du planning.
- Prévisualisation et historique des notifications.
- Génération des rapports PDF.
- Calendriers et filtres de recherche.
- Réception réelle des emails sur une adresse de test.
- Accès au planning individuel par lien secret.
- Vérification des menus et des droits d'accès selon les profils utilisateurs.

Une suite de tests automatisés est disponible dans le dossier `tests/`. Elle doit être exécutée sur une base de test isolée. Elle n'a pas été exécutée lors de la validation finale locale.

La réception réelle des notifications par email a été vérifiée sur une adresse de test valide. La suite de tests automatisés n'a pas été exécutée lors de la validation finale locale.

## Configuration des notifications et limites

- Configurez un serveur SMTP sortant et une adresse professionnelle valide pour chaque intervenant. La publication crée les emails dans la file native d'Odoo et déclenche leur envoi après validation de la transaction. La réception dépend du serveur de messagerie et le statut « envoyé » ne garantit pas la livraison finale. La prévisualisation ne déclenche aucun envoi.
- Les anciennes notifications encore en attente sont annulées lors d'une nouvelle publication concernant le même intervenant. Les tentatives SMTP et les traitements concurrents ne permettent toutefois pas de garantir une livraison strictement unique ; surveillez l'historique et la file d'envoi.
- Configurez `web.base.url` avec une URL HTTPS accessible aux destinataires. HTTP est accepté uniquement pour `localhost` et `127.0.0.1` en développement ; ces liens ne fonctionnent que sur la machine qui les ouvre.
- Les liens personnels sont des liens secrets utilisables sans connexion. Toute personne possédant un lien valide peut consulter son contenu. Les URL peuvent apparaître dans les journaux d'accès Odoo ou du proxy : limitez l'accès à ces journaux et protégez les emails. Les liens n'ont pas d'expiration automatique ; un nouveau lien remplace le précédent lors d'une notification ultérieure au même intervenant pour la même session.
- Une session publiée peut être modifiée ensuite. La page individuelle accessible par lien secret et son PDF téléchargeable reflètent la dernière version publiée, tandis que les vues et les rapports internes présentent les données courantes. Les modifications nécessitent une nouvelle validation avant republication.
- La génération automatique utilise des heuristiques et un nombre d'essais borné ; un échec ne prouve pas qu'il n'existe aucune solution. La replanification complète confirmée remplace aussi les affectations des examens pour lesquels aucune solution n'a été proposée.
- Lors des tests sur l'installation Windows Odoo 20.0-20261029, le nettoyage interne du filestore Odoo a journalisé des `PermissionError` sur des fichiers temporaires en lecture seule. Surveillez ce point dans votre environnement ; ne supprimez pas le filestore d'une base utilisée.
- La conformité au cahier des charges complet doit être confirmée avec sa version de référence, qui n'est pas incluse dans ce dépôt.
