import 'dart:async';

import 'package:dio/dio.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import '../core/locale_provider.dart';
import '../l10n/app_localizations.dart';
import '../providers.dart';
import '../shared/app_version_label.dart';
import '../shared/app_ui.dart';
import 'auth_captcha.dart';
import 'day_story_pages.dart' show wardBindFailureMessage;

class LoginPage extends ConsumerStatefulWidget {
  const LoginPage({this.bindContact = false, super.key});
  final bool bindContact;
  @override
  ConsumerState<LoginPage> createState() => _LoginPageState();
}

class _LoginPageState extends ConsumerState<LoginPage> {
  final formKey = GlobalKey<FormState>();
  final contact = TextEditingController();
  final code = TextEditingController();
  final name = TextEditingController();
  final bindingCode = TextEditingController();
  bool registering = false;
  bool wardMode = false;
  bool bindingLoading = false;
  bool codeSending = false;
  bool accountNotFound = false;
  String? formError;
  String? deliveryMessage;
  int resendSeconds = 0;
  Timer? resendTimer;

  @override
  void dispose() {
    contact.dispose();
    code.dispose();
    resendTimer?.cancel();
    name.dispose();
    bindingCode.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final auth = ref.watch(authProvider);
    final l10n = AppLocalizations.of(context);
    return Scaffold(
      appBar: AppBar(
        actions: [
          TextButton(
            onPressed: () => ref.read(localeProvider.notifier).toggle(),
            child: Text(l10n?.switchLanguage ?? 'EN'),
          ),
        ],
      ),
      body: Center(
        child: SingleChildScrollView(
          child: SizedBox(
            width: 360,
            child: Form(
              key: formKey,
              child: Column(
                mainAxisSize: MainAxisSize.min,
                children: [
                  const BrandLogo(size: 64),
                  const SizedBox(height: 12),
                  Text(l10n?.appTitle ?? '知芽',
                      style: Theme.of(context).textTheme.headlineLarge),
                  const SizedBox(height: 8),
                  if (widget.bindContact)
                    const Text("绑定登录方式")
                  else
                    SegmentedButton<bool>(
                      segments: const [
                        ButtonSegment(
                            value: true,
                            icon: Icon(Icons.child_care),
                            label: Text('我是孩子')),
                        ButtonSegment(
                            value: false,
                            icon: Icon(Icons.family_restroom),
                            label: Text('我是家长')),
                      ],
                      selected: {wardMode},
                      onSelectionChanged: (value) =>
                          setState(() => wardMode = value.first),
                    ),
                  const SizedBox(height: 24),
                  if (wardMode) ...[
                    const Text('用家长提供的 6 位绑定码进入自己的学习空间。',
                        textAlign: TextAlign.center),
                    const SizedBox(height: 16),
                    TextField(
                      key: const Key('ward-bind-code-input'),
                      controller: bindingCode,
                      enabled: !bindingLoading,
                      keyboardType: TextInputType.number,
                      textInputAction: TextInputAction.done,
                      maxLength: 6,
                      textAlign: TextAlign.center,
                      style: const TextStyle(
                        fontSize: 22,
                        letterSpacing: 6,
                        fontWeight: FontWeight.w700,
                      ),
                      decoration: const InputDecoration(
                        labelText: '家长提供的 6 位绑定码',
                        hintText: '输入 6 位数字自动进入',
                      ),
                      onChanged: (value) {
                        if (value.trim().length == 6 && !bindingLoading) {
                          _bindWard();
                        }
                      },
                      onSubmitted: (_) => _bindWard(),
                    ),
                    const SizedBox(height: 12),
                    FilledButton.icon(
                      onPressed: bindingLoading ? null : _bindWard,
                      icon: const Icon(Icons.vpn_key_outlined),
                      label: Text(bindingLoading ? '绑定中…' : '绑定并进入'),
                    ),
                  ] else ...[
                    if (registering)
                      TextFormField(
                        controller: name,
                        textInputAction: TextInputAction.next,
                        decoration: const InputDecoration(labelText: '姓名'),
                        validator: (value) =>
                            value == null || value.trim().isEmpty
                                ? '请输入姓名'
                                : null,
                      ),
                    TextFormField(
                      controller: contact,
                      enabled: !codeSending && !auth.isLoading,
                      onChanged: (_) {
                        code.clear();
                        resendTimer?.cancel();
                        if (resendSeconds != 0 ||
                            accountNotFound ||
                            formError != null ||
                            deliveryMessage != null) {
                          setState(() {
                            resendSeconds = 0;
                            accountNotFound = false;
                            formError = null;
                            deliveryMessage = null;
                          });
                        }
                      },
                      keyboardType: TextInputType.emailAddress,
                      textInputAction: TextInputAction.next,
                      autofillHints: const [AutofillHints.username],
                      decoration: const InputDecoration(labelText: '邮箱或手机号'),
                      validator: _validateContact,
                    ),
                    Row(children: [
                      Expanded(
                        child: TextFormField(
                          controller: code,
                          keyboardType: TextInputType.number,
                          textInputAction: TextInputAction.done,
                          maxLength: 6,
                          autofillHints: const [AutofillHints.oneTimeCode],
                          decoration: const InputDecoration(labelText: '验证码'),
                          onChanged: (_) {
                            if (formError != null) {
                              setState(() => formError = null);
                            }
                          },
                          validator: (value) => RegExp(r'^[0-9]{6}$')
                                  .hasMatch(value?.trim() ?? '')
                              ? null
                              : '请输入 6 位验证码',
                          onFieldSubmitted: (_) => _submit(),
                        ),
                      ),
                      const SizedBox(width: 8),
                      OutlinedButton(
                        onPressed:
                            codeSending || auth.isLoading || resendSeconds > 0
                                ? null
                                : _sendCode,
                        child: Text(codeSending
                            ? '发送中…'
                            : resendSeconds > 0
                                ? '${resendSeconds}s 后重发'
                                : '获取验证码'),
                      ),
                    ]),
                    if (deliveryMessage != null)
                      Semantics(
                        liveRegion: true,
                        child: Text(deliveryMessage!),
                      ),
                    const SizedBox(height: 20),
                    FilledButton(
                      onPressed: auth.isLoading || codeSending ? null : _submit,
                      child: Text(
                        auth.isLoading
                            ? '请稍候…'
                            : widget.bindContact
                                ? '确认绑定'
                                : registering
                                    ? '注册并登录'
                                    : '登录',
                      ),
                    ),
                    if (formError != null) ...[
                      const SizedBox(height: 8),
                      Semantics(
                        liveRegion: true,
                        child: Text(formError!,
                            style: TextStyle(
                                color: Theme.of(context).colorScheme.error)),
                      ),
                    ],
                    if (accountNotFound) ...[
                      const SizedBox(height: 8),
                      Semantics(
                        liveRegion: true,
                        child: Text(
                            _isEmail(contact.text)
                                ? '该邮箱尚未注册，请先注册'
                                : '该手机号尚未注册，请先注册',
                            style: TextStyle(
                                color: Theme.of(context).colorScheme.error)),
                      ),
                    ],
                    if (!widget.bindContact)
                      TextButton(
                        onPressed: auth.isLoading || codeSending
                            ? null
                            : () => setState(() {
                                  registering = !registering;
                                  accountNotFound = false;
                                  formError = null;
                                }),
                        child: Text(registering
                            ? '已有账号？去登录'
                            : accountNotFound
                                ? '去注册'
                                : '没有账号？去注册'),
                      ),
                  ],
                  if (kDebugMode) ...[
                    const SizedBox(height: 12),
                    SelectableText(
                      '测试服务：$apiBaseUrl',
                      textAlign: TextAlign.center,
                      style: Theme.of(context).textTheme.bodySmall,
                    ),
                  ],
                  const SizedBox(height: 12),
                  const AppVersionLabel(),
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }

  bool _isEmail(String value) => value.contains('@');

  String? _validateContact(String? value) {
    final account = value?.trim() ?? '';
    if (account.isEmpty) return '请输入邮箱或手机号';
    if (_isEmail(account)) {
      return account.length <= 255 &&
              RegExp(r'^[^@\s]+@[^@\s]+\.[^@\s]+$').hasMatch(account)
          ? null
          : '请输入有效的邮箱地址';
    }
    return RegExp(r'^(?:\+86)?1[3-9][0-9]{9}$').hasMatch(account)
        ? null
        : '请输入有效的邮箱或中国大陆手机号';
  }

  Future<void> _sendCode() async {
    final account = contact.text.trim();
    final error = _validateContact(account);
    if (error != null) {
      setState(() => formError = error);
      return;
    }
    if (formError != null) setState(() => formError = null);
    setState(() => codeSending = true);
    try {
      FocusScope.of(context).unfocus();
      final token = await ref.read(guardianCaptchaProvider)(context);
      if (!mounted || token == null) return;
      await ref.read(apiProvider).sendVerificationCode(account, token);
      if (!mounted) return;
      code.clear();
      resendTimer?.cancel();
      final localNumber =
          _isEmail(account) ? null : account.replaceFirst('+86', '');
      setState(() {
        resendSeconds = 60;
        deliveryMessage = localNumber == null
            ? '验证码已发送至你的邮箱'
            : '短信验证码已发送至 ${localNumber.substring(0, 3)}****${localNumber.substring(7)}';
      });
      resendTimer = Timer.periodic(const Duration(seconds: 1), (timer) {
        if (!mounted) return timer.cancel();
        setState(() => resendSeconds--);
        if (resendSeconds <= 0) timer.cancel();
      });
    } catch (error) {
      if (!mounted) return;
      FocusScope.of(context).unfocus();
      setState(() => formError = _messageFor(error));
    } finally {
      if (mounted) setState(() => codeSending = false);
    }
  }

  Future<void> _bindWard() async {
    final code = bindingCode.text.trim();
    if (code.length != 6) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('请输入 6 位绑定码')),
      );
      return;
    }
    setState(() => bindingLoading = true);
    try {
      final id = await ref.read(apiProvider).bindWard(code);
      if (!mounted) return;
      ref.read(authProvider.notifier).enterWard(id);
      context.go('/ward-day/$id');
    } catch (error) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text(wardBindFailureMessage(error))),
      );
    } finally {
      if (mounted) setState(() => bindingLoading = false);
    }
  }

  Future<void> _submit() async {
    if (codeSending || ref.read(authProvider).isLoading) return;
    if (!(formKey.currentState?.validate() ?? false)) return;
    if (accountNotFound || formError != null) {
      setState(() {
        accountNotFound = false;
        formError = null;
      });
    }
    try {
      if (widget.bindContact) {
        await ref
            .read(apiProvider)
            .bindContact(contact.text.trim(), code.text.trim());
        if (mounted) Navigator.pop(context, true);
        return;
      }
      if (registering) {
        await ref.read(authProvider.notifier).register(
              name.text.trim(),
              contact.text.trim(),
              code.text.trim(),
            );
      } else {
        await ref.read(authProvider.notifier).login(
              contact.text.trim(),
              code.text.trim(),
            );
      }
    } catch (error) {
      if (!mounted) return;
      FocusScope.of(context).unfocus();
      if (!registering && _isAccountNotFound(error)) {
        setState(() => accountNotFound = true);
        return;
      }
      setState(() => formError = _messageFor(error));
    }
  }

  bool _isAccountNotFound(Object error) {
    if (error is! DioException ||
        error.requestOptions.path != '/auth/login' ||
        error.response?.statusCode != 404) {
      return false;
    }
    final data = error.response?.data;
    return data is Map && data['detail'] == 'account not found';
  }

  String _messageFor(Object error) {
    if (error is! DioException) return '操作失败，请稍后重试';
    switch (error.type) {
      case DioExceptionType.connectionTimeout:
      case DioExceptionType.sendTimeout:
      case DioExceptionType.receiveTimeout:
      case DioExceptionType.transformTimeout:
        return '连接服务超时，请检查网络或服务地址';
      case DioExceptionType.connectionError:
        return '无法连接服务，请检查网络或服务地址';
      case DioExceptionType.badResponse:
        final status = error.response?.statusCode;
        if (status == 400) return '验证码无效或已过期，请重新获取';
        if (status == 403 && codeSending) return '人机验证未通过，请重新验证';
        if (status == 404) return '请求的服务暂不可用，请稍后重试';
        if (status == 429) return '请求过于频繁，请稍后再试';
        if (status == 401) return '登录失败，请重试';
        if (status == 409) {
          return widget.bindContact
              ? '该联系方式无法绑定'
              : _isEmail(contact.text)
                  ? '该邮箱已注册，请直接登录'
                  : '该手机号已注册，请直接登录';
        }
        if (status == 422) return '提交的信息不符合要求，请检查后重试';
        if (status != null && status >= 500) return '服务暂时不可用，请稍后重试';
        return '请求失败，请稍后重试';
      case DioExceptionType.cancel:
      case DioExceptionType.badCertificate:
      case DioExceptionType.unknown:
        return '网络请求失败，请检查网络后重试';
    }
  }
}
