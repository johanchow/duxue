// ignore: unused_import
import 'package:intl/intl.dart' as intl;
import 'app_localizations.dart';

// ignore_for_file: type=lint

/// The translations for Chinese (`zh`).
class AppLocalizationsZh extends AppLocalizations {
  AppLocalizationsZh([String locale = 'zh']) : super(locale);

  @override
  String get appTitle => '知芽';

  @override
  String get switchLanguage => 'EN';

  @override
  String get guardianLoginTitle => '家长登录';

  @override
  String get wardBindTitle => '学生扫码绑定';

  @override
  String get emailLogin => '邮箱登录';

  @override
  String get phoneLogin => '手机号登录';

  @override
  String get sendCode => '获取验证码';

  @override
  String get signIn => '登录';

  @override
  String get register => '注册';

  @override
  String get signOut => '退出登录';

  @override
  String get retry => '重试';

  @override
  String get cancel => '取消';

  @override
  String get confirm => '确认';
}
