import 'package:material_ui/material_ui.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:suman_call_assistant/main.dart';

void main() {
  testWidgets('microphone probe requires explicit consent', (tester) async {
    tester.view.physicalSize = const Size(1200, 2400);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);
    await tester.pumpWidget(const MaterialApp(home: DiagnosticsPage()));
    final probe = find.widgetWithText(FilledButton, 'Measure microphone for 3 seconds');
    expect(tester.widget<FilledButton>(probe).onPressed, isNull);
    await tester.ensureVisible(find.byType(CheckboxListTile));
    await tester.tap(find.byType(CheckboxListTile));
    await tester.pump();
    expect(tester.widget<FilledButton>(probe).onPressed, isNotNull);
    expect(find.text("Suman's Call Diagnostics"), findsOneWidget);
  });
}
