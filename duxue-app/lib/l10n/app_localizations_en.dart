// ignore: unused_import
import 'package:intl/intl.dart' as intl;
import 'app_localizations.dart';

// ignore_for_file: type=lint

/// The translations for English (`en`).
class AppLocalizationsEn extends AppLocalizations {
  AppLocalizationsEn([String locale = 'en']) : super(locale);

  @override
  String get appTitle => 'Zhiya';

  @override
  String get switchLanguage => '中文';

  @override
  String get guardianLoginTitle => 'Guardian Sign In';

  @override
  String get wardBindTitle => 'Student Binding';

  @override
  String get emailLogin => 'Email';

  @override
  String get phoneLogin => 'Phone';

  @override
  String get sendCode => 'Send Code';

  @override
  String get signIn => 'Sign In';

  @override
  String get register => 'Register';

  @override
  String get signOut => 'Sign Out';

  @override
  String get retry => 'Retry';

  @override
  String get cancel => 'Cancel';

  @override
  String get confirm => 'Confirm';
}
