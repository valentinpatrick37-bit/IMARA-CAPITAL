import 'package:flutter/material.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:supabase_flutter/supabase_flutter.dart';

import 'app_language.dart';
import 'core.dart';
import 'screens/home_shell.dart';
import 'screens/setup_screen.dart';
import 'screens/welcome_screen.dart';
import 'theme.dart';

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  final prefs = await SharedPreferences.getInstance();
  await AppLanguage.initialize(prefs);
  final url = kEnvUrl.isNotEmpty ? kEnvUrl : (prefs.getString('sb_url') ?? '');
  final key = kEnvKey.isNotEmpty ? kEnvKey : (prefs.getString('sb_key') ?? '');
  var ready = false;
  if (url.isNotEmpty && key.isNotEmpty) {
    ready = await initSupabase(url, key);
  }
  runApp(ImaraApp(prefs: prefs, configured: ready));
}

class ImaraApp extends StatefulWidget {
  final SharedPreferences prefs;
  final bool configured;
  const ImaraApp({super.key, required this.prefs, required this.configured});
  @override
  State<ImaraApp> createState() => _ImaraAppState();
}

class _ImaraAppState extends State<ImaraApp> {
  late bool configured = widget.configured;

  @override
  Widget build(BuildContext context) {
    return ValueListenableBuilder<String>(
      valueListenable: AppLanguage.code,
      builder: (context, language, _) => MaterialApp(
        title: 'IMARA Capital',
        debugShowCheckedModeBanner: false,
        theme: buildTheme(),
        home: configured
            ? const AuthGate()
            : SetupScreen(prefs: widget.prefs, onConfigured: () => setState(() => configured = true)),
      ),
    );
  }
}

class AuthGate extends StatelessWidget {
  const AuthGate({super.key});
  @override
  Widget build(BuildContext context) {
    return StreamBuilder<AuthState>(
      stream: Supabase.instance.client.auth.onAuthStateChange,
      builder: (context, snapshot) {
        final session = Supabase.instance.client.auth.currentSession;
        return session != null ? const HomeShell() : const WelcomeScreen();
      },
    );
  }
}
