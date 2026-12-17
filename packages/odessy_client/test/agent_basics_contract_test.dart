import 'package:odessy_client/odessy_client.dart';
import 'package:test/test.dart';

void main() {
  test('access modes keep their wire names', () {
    expect(AccessMode.values.map((mode) => mode.name), ['ask', 'auto', 'full']);
  });
}
