import 'package:flutter/material.dart';
import '../app_language.dart';
import '../app_language.dart';
import 'package:shared_preferences/shared_preferences.dart';
import '../core.dart';
import '../logo.dart';
import '../theme.dart';

/// Affiché uniquement si l'APK n'a pas été compilé avec SUPABASE_URL / SUPABASE_ANON_KEY.
class SetupScreen extends StatefulWidget {
  final SharedPreferences prefs;
  final VoidCallback onConfigured;
  const SetupScreen({super.key, required this.prefs, required this.onConfigured});
  @override
  State<SetupScreen> createState() => _SetupScreenState();
}

class _SetupScreenState extends State<SetupScreen> {
  final url = TextEditingController();
  final key = TextEditingController();
  bool busy = false;
  String? error;

  Future<void> save() async {
    setState(() {
      busy = true;
      error = null;
    });
    final u = url.text.trim();
    final k = key.text.trim();
    final err = await probeSupabase(u, k);
    if (err != null) {
      if (!mounted) return;
      setState(() {
        error = err;
        busy = false;
      });
      return;
    }
    final ok = await initSupabase(u, k);
    if (!ok) {
      if (!mounted) return;
      setState(() {
        error = 'Initialisation impossible.';
        busy = false;
      });
      return;
    }
    await widget.prefs.setString('sb_url', u);
    await widget.prefs.setString('sb_key', k);
    widget.onConfigured();
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      body: SafeArea(
        child: ListView(
          padding: const EdgeInsets.all(24),
          children: [
            const SizedBox(height: 16),
            const Center(child: ImaraMark(size: 90)),
            const SizedBox(height: 20),
            Text(AppLanguage.tr('Configuration'),
                style: TextStyle(color: Palette.gold, fontSize: 22, fontWeight: FontWeight.w800, letterSpacing: 2)),
            const SizedBox(height: 8),
            Text(AppLanguage.tr('Colle l’URL du projet Supabase et la clé « anon public ». Jamais la clé service_role.'),
              style: TextStyle(color: Palette.muted),
            ),
            const SizedBox(height: 20),
            TextField(
              controller: url,
              autocorrect: false,
              keyboardType: TextInputType.url,
              decoration: const InputDecoration(labelText: AppLanguage.tr('URL Supabase (https://xxxx.supabase.co)')),
            ),
            const SizedBox(height: 12),
            TextField(
              controller: key,
              autocorrect: false,
              minLines: 1,
              maxLines: 3,
              decoration: const InputDecoration(labelText: AppLanguage.tr('Clé anon public')),
            ),
            if (error != null) ...[
              const SizedBox(height: 12),
              Text(error!, style: const TextStyle(color: Palette.red)),
            ],
            const SizedBox(height: 20),
            ElevatedButton(
              onPressed: busy ? null : save,
              child: busy
                  ? const SizedBox(width: 20, height: 20, child: CircularProgressIndicator(strokeWidth: 2))
                  : Text(AppLanguage.tr('ENREGISTRER')),
            ),
          ],
        ),
      ),
    );
  }
}
