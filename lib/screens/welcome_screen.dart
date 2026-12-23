import 'package:flutter/material.dart';
import '../app_language.dart';
import '../app_language.dart';
import '../logo.dart';
import '../theme.dart';
import 'login_screen.dart';

class WelcomeScreen extends StatelessWidget {
  const WelcomeScreen({super.key});
  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: Colors.black,
      body: SafeArea(
        child: Padding(
          padding: const EdgeInsets.symmetric(horizontal: 28),
          child: Column(
            children: [
              const Spacer(flex: 3),
              const ImaraMark(size: 190),
              const SizedBox(height: 8),
              Text(AppLanguage.tr('IMARA'),
                  style: TextStyle(color: Palette.gold, fontSize: 52, fontWeight: FontWeight.w300, letterSpacing: 4)),
              const SizedBox(height: 4),
              Text(AppLanguage.tr('CAPITAL'),
                  style: TextStyle(color: Palette.gold, fontSize: 20, fontWeight: FontWeight.w300, letterSpacing: 6)),
              const Spacer(flex: 2),
              Text(AppLanguage.tr('ROOTED IN STRENGTH. BUILT FOR GENERATIONS'),
                  textAlign: TextAlign.center,
                  style: TextStyle(color: Palette.gold, fontSize: 11, letterSpacing: 3, fontWeight: FontWeight.w600)),
              const SizedBox(height: 28),
              ElevatedButton(
                onPressed: () => Navigator.of(context).push(MaterialPageRoute(builder: (_) => const LoginScreen())),
                child: Text(AppLanguage.tr('ACCÉDER À IMARA')),
              ),
              const SizedBox(height: 14),
              Text(AppLanguage.tr('PRIVATE TRADING WORKSPACE'),
                  style: TextStyle(color: Palette.muted, fontSize: 11, letterSpacing: 3)),
              const Spacer(flex: 2),
            ],
          ),
        ),
      ),
    );
  }
}
