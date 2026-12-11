import 'package:flutter/material.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:supabase_flutter/supabase_flutter.dart';

import 'core.dart';
import 'screens/home_shell.dart';
import 'screens/setup_screen.dart';
import 'screens/welcome_screen.dart';
import 'theme.dart';

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();

  try {
    final prefs = await SharedPreferences.getInstance();
    final url = kEnvUrl.isNotEmpty ? kEnvUrl : (prefs.getString('sb_url') ?? '');
    final key = kEnvKey.isNotEmpty ? kEnvKey : (prefs.getString('sb_key') ?? '');
    var ready = false;
    if (url.isNotEmpty && key.isNotEmpty) {
      ready = await initSupabase(url, key);
    }
    runApp(ImaraApp(prefs: prefs, configured: ready));
  } catch (error, stackTrace) {
    // Keep the process alive and show the actual bootstrap failure instead of
    // letting Android display only its generic "app has a bug" dialog.
    debugPrint('IMARA_BOOTSTRAP_ERROR: $error');
    debugPrintStack(stackTrace: stackTrace);
    runApp(StartupFailureApp(message: error.toString()));
  }
}

class StartupFailureApp extends StatelessWidget {
  final String message;
  const StartupFailureApp({super.key, required this.message});

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      title: 'IMARA Capital - startup error',
      debugShowCheckedModeBanner: false,
      theme: buildTheme(),
      home: Scaffold(
        appBar: AppBar(title: const Text('IMARA Capital')),
        body: SafeArea(
          child: Padding(
            padding: const EdgeInsets.all(24),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                const Icon(Icons.error_outline, color: Colors.red, size: 44),
                const SizedBox(height: 16),
                const Text(
                  'Échec de l’initialisation',
                  style: TextStyle(fontSize: 20, fontWeight: FontWeight.bold),
                ),
                const SizedBox(height: 12),
                const Text(
                  'IMARA a démarré, mais un composant essentiel n’a pas pu être initialisé. '
                  'Transmets ce message au support pour identifier le correctif.',
                ),
                const SizedBox(height: 16),
                SelectableText(message),
              ],
            ),
          ),
        ),
      ),
    );
  }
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
    return MaterialApp(
      title: 'IMARA Capital',
      debugShowCheckedModeBanner: false,
      theme: buildTheme(),
      home: configured
          ? const AuthGate()
          : SetupScreen(prefs: widget.prefs, onConfigured: () => setState(() => configured = true)),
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
