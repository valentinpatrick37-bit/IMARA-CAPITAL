import 'package:flutter/material.dart';
import '../app_language.dart';
import 'package:supabase_flutter/supabase_flutter.dart';
import '../logo.dart';
import '../theme.dart';

class LoginScreen extends StatefulWidget {
  const LoginScreen({super.key});
  @override
  State<LoginScreen> createState() => _LoginScreenState();
}

class _LoginScreenState extends State<LoginScreen> {
  final email = TextEditingController();
  final pass = TextEditingController();
  bool busy = false;
  String? error;

  Future<void> submit() async {
    setState(() {
      busy = true;
      error = null;
    });
    try {
      await Supabase.instance.client.auth.signInWithPassword(
        email: email.text.trim(),
        password: pass.text,
      );
      if (!mounted) return;
      Navigator.of(context).popUntil((r) => r.isFirst);
    } on AuthException catch (e) {
      if (!mounted) return;
      setState(() => error = e.message);
    } catch (e) {
      if (!mounted) return;
      setState(() => error = e.toString());
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(),
      body: ListView(
        padding: const EdgeInsets.all(24),
        children: [
          const Center(child: ImaraMark(size: 90)),
          const SizedBox(height: 24),
          Text(AppLanguage.tr('Connexion'),
              style: TextStyle(color: Palette.gold, fontSize: 22, fontWeight: FontWeight.w800, letterSpacing: 2)),
          const SizedBox(height: 20),
          TextField(
            controller: email,
            keyboardType: TextInputType.emailAddress,
            autocorrect: false,
            decoration: const InputDecoration(labelText: AppLanguage.tr('E-mail')),
          ),
          const SizedBox(height: 12),
          TextField(
            controller: pass,
            obscureText: true,
            decoration: const InputDecoration(labelText: AppLanguage.tr('Mot de passe')),
            onSubmitted: (_) => submit(),
          ),
          if (error != null) ...[
            const SizedBox(height: 12),
            Text(error!, style: const TextStyle(color: Palette.red)),
          ],
          const SizedBox(height: 20),
          ElevatedButton(
            onPressed: busy ? null : submit,
            child: busy
                ? const SizedBox(width: 20, height: 20, child: CircularProgressIndicator(strokeWidth: 2))
                : Text(AppLanguage.tr('SE CONNECTER')),
          ),
        ],
      ),
    );
  }
}
