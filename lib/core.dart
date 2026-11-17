import 'dart:io';
import 'package:supabase_flutter/supabase_flutter.dart';

const String kEnvUrl = String.fromEnvironment('SUPABASE_URL');
const String kEnvKey = String.fromEnvironment('SUPABASE_ANON_KEY');

bool _supabaseReady = false;

Future<bool> initSupabase(String url, String key) async {
  if (_supabaseReady) return true;
  try {
    await Supabase.initialize(url: url, anonKey: key);
    _supabaseReady = true;
    return true;
  } catch (_) {
    return false;
  }
}

/// Vérifie l'URL et la clé anon avant d'initialiser Supabase. Retourne null si OK.
Future<String?> probeSupabase(String url, String key) async {
  try {
    final base = url.trim().replaceAll(RegExp(r'/+$'), '');
    final client = HttpClient()..connectionTimeout = const Duration(seconds: 8);
    final req = await client.getUrl(Uri.parse('$base/auth/v1/health'));
    req.headers.set('apikey', key.trim());
    final res = await req.close();
    final code = res.statusCode;
    client.close();
    if (code == 200) return null;
    return 'Réponse $code : vérifie l’URL et la clé anon.';
  } catch (e) {
    return 'Connexion impossible : $e';
  }
}
