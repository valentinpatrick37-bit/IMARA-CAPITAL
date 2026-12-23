import 'package:flutter/foundation.dart';
import 'package:shared_preferences/shared_preferences.dart';

class AppLanguage {
  AppLanguage._();

  static final ValueNotifier<String> code = ValueNotifier<String>('fr');

  static Future<void> initialize(SharedPreferences prefs) async {
    final saved = prefs.getString('app_language');
    code.value = saved == 'en' ? 'en' : 'fr';
  }

  static Future<void> set(String value) async {
    final normalized = value == 'en' ? 'en' : 'fr';
    code.value = normalized;
    final prefs = await SharedPreferences.getInstance();
    await prefs.setString('app_language', normalized);
  }

  static bool get isEnglish => code.value == 'en';
  static String text(String fr, String en) => isEnglish ? en : fr;
}
