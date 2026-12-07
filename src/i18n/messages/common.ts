import { defineMessages } from '../define';

/** common: the app shell and words used everywhere. See ../define.ts; keys start with "common.". */
export default defineMessages('common', {
  'common.language': { fr: 'Langue', en: 'Language' },
  'common.sessionExpired': {
    fr: 'Votre session a expiré. Veuillez vous reconnecter.',
    en: 'Your session has expired. Please sign in again.',
  },
  // A session changed in another tab of the same browser (#238).
  'common.signedOutElsewhere': {
    fr: 'Vous avez été déconnecté dans un autre onglet.',
    en: 'You were signed out in another tab.',
  },
  'common.switchedAccount': {
    fr: 'Un autre compte s’est connecté dans un autre onglet. Vous êtes maintenant connecté en tant que {name}.',
    en: 'Another account signed in from another tab. You are now signed in as {name}.',
  },
  'common.signedInElsewhere': {
    fr: 'Connexion effectuée dans un autre onglet. Vous êtes connecté en tant que {name}.',
    en: 'You signed in from another tab. You are signed in as {name}.',
  },
  'common.sessionChangedElsewhere': {
    fr: 'La session a changé dans un autre onglet. Cet onglet vient de se mettre à jour.',
    en: 'The session changed in another tab. This tab has just been updated.',
  },
  'common.requestFailed': { fr: 'La requête a échoué ({status})', en: 'Request failed ({status})' },
  'common.couldNotLoad': { fr: 'Impossible de charger les données', en: 'Could not load data' },
  'common.couldNotUpdateNotifications': {
    fr: 'Impossible de mettre à jour les notifications',
    en: 'Could not update notifications',
  },
  'common.couldNotSubmitLeave': {
    fr: "Impossible d'envoyer la demande de congé",
    en: 'Could not submit the leave request',
  },
  'common.couldNotApprove': { fr: "Impossible d'approuver la demande", en: 'Could not approve the request' },
  'common.couldNotReject': { fr: 'Impossible de refuser la demande', en: 'Could not reject the request' },
  'common.accessDenied': { fr: 'Accès refusé', en: 'Access denied' },
  'common.noPermissionLeave': {
    fr: "Vous n'avez pas l'autorisation de consulter les demandes de congé.",
    en: 'You do not have permission to view leave requests.',
  },
  'common.noPermissionPage': {
    fr: "Vous n'avez pas l'autorisation de consulter cette page.",
    en: 'You do not have permission to view this page.',
  },
  'common.unknownScreen': { fr: "Cet écran n'existe pas", en: 'This screen does not exist' },
  'common.unknownScreenHint': {
    fr: 'Le lien suivi mène à un écran inconnu. Revenez au tableau de bord.',
    en: 'The link you followed leads to an unknown screen. Go back to the dashboard.',
  },
  'common.backToDashboard': { fr: 'Retour au tableau de bord', en: 'Back to the dashboard' },
  'common.signingIn': { fr: 'Connexion en cours…', en: 'Signing you in…' },
  'common.someDataNotLoaded': {
    fr: "Certaines données n'ont pas pu être chargées",
    en: 'Some data could not be loaded',
  },
  'common.retry': { fr: 'Réessayer', en: 'Retry' },
  'common.nav.logoLink': { fr: "DI Xpertia, tableau de bord", en: "DI Xpertia, dashboard" },


  // Business statuses, as StatusBadge shows them. The key is the API's English
  // value, which also picks the badge's colour. French agrees with the noun it
  // describes: a facture or a demande (feminine), a compte (masculine).
  'common.status.Draft': { fr: 'Brouillon', en: 'Draft' },
  'common.status.Sent': { fr: 'Envoyée', en: 'Sent' },
  'common.status.Paid': { fr: 'Payée', en: 'Paid' },
  'common.status.Overdue': { fr: 'En retard', en: 'Overdue' },
  'common.status.Cancelled': { fr: 'Annulée', en: 'Cancelled' },
  'common.status.Pending': { fr: 'En attente', en: 'Pending' },
  'common.status.Approved': { fr: 'Approuvée', en: 'Approved' },
  'common.status.Rejected': { fr: 'Refusée', en: 'Rejected' },
  'common.status.Processed': { fr: 'Traitée', en: 'Processed' },
  'common.status.Completed': { fr: 'Finalisée', en: 'Completed' },
  'common.status.Archived': { fr: 'Archivée', en: 'Archived' },
  'common.status.To verify': { fr: 'À vérifier', en: 'To verify' },
  'common.status.Active': { fr: 'Actif', en: 'Active' },
  'common.status.Inactive': { fr: 'Inactif', en: 'Inactive' },
  'common.status.On leave': { fr: 'En congé', en: 'On leave' },
  'common.status.Terminated': { fr: 'Parti', en: 'Terminated' },

  // Leave types, as the API names them.
  'common.leaveType.Annual Leave': { fr: 'Congé payé', en: 'Annual Leave' },
  'common.leaveType.Sick Leave': { fr: 'Congé maladie', en: 'Sick Leave' },
  'common.leaveType.Unpaid Leave': { fr: 'Congé sans solde', en: 'Unpaid Leave' },
  'common.leaveType.Personal Day': { fr: 'Jour personnel', en: 'Personal Day' },

  // The app shell: navigation, header, sidebar (#135).
  'common.nav.dashboard': { fr: 'Tableau de bord', en: 'Dashboard' },
  'common.nav.invoices': { fr: 'Factures', en: 'Invoices' },
  'common.nav.leaveRequests': { fr: 'Demandes de congé', en: 'Leave Requests' },
  'common.nav.payslips': { fr: 'Bulletins de paie', en: 'Payslips' },
  'common.nav.team': { fr: 'Équipe', en: 'Team' },
  'common.nav.teamManagement': { fr: "Gestion de l'équipe", en: 'Team Management' },
  'common.nav.users': { fr: 'Utilisateurs', en: 'Users' },
  'common.nav.enquiries': { fr: 'Demandes de contact', en: 'Enquiries' },
  'common.nav.demos': { fr: 'Démos', en: 'Demos' },
  'common.nav.clients': { fr: 'Clients', en: 'Clients' },
  'common.nav.notifications': { fr: 'Notifications', en: 'Notifications' },
  'common.nav.settings': { fr: 'Paramètres', en: 'Settings' },
  'common.nav.main': { fr: 'Navigation principale', en: 'Main' },
  'common.nav.navigation': { fr: 'Navigation', en: 'Navigation' },
  'common.nav.open': { fr: 'Ouvrir la navigation', en: 'Open navigation' },
  'common.nav.close': { fr: 'Fermer la navigation', en: 'Close navigation' },
  'common.nav.breadcrumb': { fr: "Fil d'Ariane", en: 'Breadcrumb' },

  'common.role.admin': { fr: 'Admin', en: 'Admin' },
  'common.role.accountant': { fr: 'Comptable', en: 'Accountant' },
  'common.role.employee': { fr: 'Employé', en: 'Employee' },

  'common.header.notificationsUnread': {
    fr: { one: 'Notifications, {count} non lue', other: 'Notifications, {count} non lues' },
    en: { one: 'Notifications, {count} unread', other: 'Notifications, {count} unread' },
  },
  'common.header.userMenu': { fr: 'Menu utilisateur', en: 'User menu' },
  'common.header.profile': { fr: 'Profil', en: 'Profile' },
  'common.signOut': { fr: 'Se déconnecter', en: 'Sign out' },
  'common.skipToContent': { fr: 'Aller au contenu', en: 'Skip to content' },

  // Shared UI: dialogs, toasts, tables.
  'common.close': { fr: 'Fermer', en: 'Close' },
  'common.cancel': { fr: 'Annuler', en: 'Cancel' },
  'common.confirm': { fr: 'Confirmer', en: 'Confirm' },
  'common.delete': { fr: 'Supprimer', en: 'Delete' },
  'common.dismissNotification': { fr: 'Fermer la notification', en: 'Dismiss notification' },
  'common.cannotBeUndone': { fr: 'Cette action est irréversible.', en: 'This cannot be undone.' },
  'common.table.empty': { fr: 'Rien pour le moment', en: 'Nothing here yet' },
  'common.table.loading': { fr: 'Chargement…', en: 'Loading...' },
  'common.table.error': { fr: 'Impossible de charger cette liste', en: 'Could not load this list' },
  'common.pagination.label': { fr: 'Pagination', en: 'Pagination' },
  'common.pagination.of': { fr: 'sur', en: 'of' },
  'common.pagination.results': { fr: 'résultats', en: 'results' },
  'common.pagination.previous': { fr: 'Page précédente', en: 'Previous page' },
  'common.pagination.next': { fr: 'Page suivante', en: 'Next page' },
  'common.pagination.page': { fr: 'Page {n}', en: 'Page {n}' },

  // The notifications screen and the header's notification menu.
  'common.notifications.title': { fr: 'Notifications', en: 'Notifications' },
  'common.notifications.subtitle': {
    fr: 'Toutes vos alertes et vos messages.',
    en: 'Stay updated with all your alerts and messages.',
  },
  'common.notifications.markAllRead': { fr: 'Tout marquer comme lu', en: 'Mark all read' },
  'common.notifications.markRead': { fr: 'Marquer comme lu', en: 'Mark read' },
  'common.notifications.clearAll': { fr: 'Tout effacer', en: 'Clear all' },
  'common.notifications.none': { fr: 'Aucune notification', en: 'No notifications' },
  'common.notifications.deleteSelected': {
    fr: { one: 'Supprimer {count} notification ?', other: 'Supprimer {count} notifications ?' },
    en: { one: 'Delete {count} notification?', other: 'Delete {count} notifications?' },
  },
  'common.notifications.deleteAll': { fr: 'Supprimer toutes les notifications ?', en: 'Delete all notifications?' },
  'common.notifications.deleteAllConfirm': { fr: 'Tout supprimer', en: 'Delete all' },
  'common.notifications.type': { fr: 'Type', en: 'Type' },
  'common.notifications.status': { fr: 'Statut', en: 'Status' },
  'common.notifications.filter.all': { fr: 'Toutes', en: 'All' },
  'common.notifications.filter.info': { fr: 'Info', en: 'Info' },
  'common.notifications.filter.success': { fr: 'Succès', en: 'Success' },
  'common.notifications.filter.warning': { fr: 'Alerte', en: 'Warning' },
  'common.notifications.filter.error': { fr: 'Erreur', en: 'Error' },
  'common.notifications.filter.unread': { fr: 'Non lues', en: 'Unread' },
  'common.notifications.filter.read': { fr: 'Lues', en: 'Read' },
  'common.notifications.selected': {
    fr: { one: 'sélectionnée', other: 'sélectionnées' },
    en: { one: 'selected', other: 'selected' },
  },
  'common.notifications.allCaughtUp': { fr: 'Vous êtes à jour', en: "You're all caught up" },
  'common.notifications.noMatch': { fr: 'Aucune notification ne correspond', en: 'No notifications match' },
  'common.notifications.tryAnother': { fr: 'Essayez un autre type ou statut.', en: 'Try another type or status.' },
  'common.notifications.selectAll': { fr: 'Tout sélectionner', en: 'Select all' },
  'common.notifications.selectOne': { fr: 'Sélectionner : {message}', en: 'Select: {message}' },
  'common.notifications.read': { fr: 'Lue', en: 'Read' },
  'common.notifications.noun': {
    fr: { one: 'notification', other: 'notifications' },
    en: { one: 'notification', other: 'notifications' },
  },
    'common.notification.invoice_flagged': {
    fr: 'Facture {ref} signalée : {comment}',
    en: 'Invoice {ref} flagged: {comment}',
  },

  // The settings screen.
  'common.settings.title': { fr: 'Paramètres', en: 'Settings' },
  'common.settings.subtitle': {
    fr: 'Gérez votre profil, vos préférences et votre compte.',
    en: 'Manage your profile, preferences, and account settings.',
  },
  'common.settings.profile': { fr: 'Profil', en: 'Profile' },
  'common.settings.appearance': { fr: 'Apparence', en: 'Appearance' },
  'common.settings.theme': { fr: 'Thème', en: 'Theme' },
  'common.settings.themeHint': {
    fr: '« Système » suit le réglage de votre appareil. Enregistré dans ce navigateur.',
    en: 'System follows your device setting. Saved in this browser.',
  },
  'common.settings.theme.system': { fr: 'Système', en: 'System' },
  'common.settings.theme.light': { fr: 'Clair', en: 'Light' },
  'common.settings.theme.dark': { fr: 'Sombre', en: 'Dark' },
  'common.settings.notificationPreferences': { fr: 'Préférences de notification', en: 'Notification Preferences' },
  'common.settings.emailNotifications': { fr: 'Notifications par e-mail', en: 'Email Notifications' },
  'common.settings.pushNotifications': { fr: 'Notifications push', en: 'Push Notifications' },
  'common.settings.interfaceLanguage': { fr: "Langue de l'interface", en: 'Interface language' },
  'common.settings.changePassword': { fr: 'Changer le mot de passe', en: 'Change Password' },
  'common.settings.currentPassword': { fr: 'Mot de passe actuel', en: 'Current password' },
  'common.settings.newPassword': { fr: 'Nouveau mot de passe', en: 'New password' },
  'common.settings.confirmNewPassword': { fr: 'Confirmer le mot de passe', en: 'Confirm new password' },
  'common.settings.updatePassword': { fr: 'Mettre à jour', en: 'Update password' },
  'common.settings.passwordFillAll': { fr: 'Remplissez les trois champs.', en: 'Fill in all three fields.' },
  'common.settings.passwordMismatch': {
    fr: 'Les deux nouveaux mots de passe ne correspondent pas.',
    en: 'The two new passwords do not match.',
  },
  'common.settings.passwordTooShort': {
    fr: 'Le nouveau mot de passe doit comporter au moins {min} caractères.',
    en: 'The new password must be at least {min} characters.',
  },
  'common.settings.passwordChanged': {
    fr: 'Mot de passe modifié. Vos autres sessions ont été fermées.',
    en: 'Password changed. You are signed out everywhere else.',
  },
  'common.settings.dangerZone': { fr: 'Zone sensible', en: 'Danger Zone' },
});
