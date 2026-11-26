"""Request the shared ADC trigger and BUSY inputs with libgpiod v1 or v2."""
from contextlib import ExitStack, contextmanager

CONVST = 23


@contextmanager
def request_adc_gpio(chip, busy_offsets, consumer):
    import gpiod

    if hasattr(gpiod, "request_lines"):
        from gpiod.line import Direction, Value

        config = {CONVST: gpiod.LineSettings(
            direction=Direction.OUTPUT, output_value=Value.INACTIVE)}
        for offset in busy_offsets:
            config[offset] = gpiod.LineSettings(direction=Direction.INPUT)
        with gpiod.request_lines(chip, consumer=consumer, config=config) as request:
            def trigger(active):
                request.set_value(CONVST, Value.ACTIVE if active else Value.INACTIVE)

            def busy(offset):
                return request.get_value(offset) == Value.ACTIVE

            yield trigger, busy
        return

    if not hasattr(gpiod, "LINE_REQ_DIR_OUT"):
        raise RuntimeError("Unsupported gpiod module; install python3-libgpiod")

    with ExitStack() as stack:
        controller = gpiod.Chip(chip)
        stack.callback(controller.close)
        convert = controller.get_line(CONVST)
        convert.request(consumer=consumer, type=gpiod.LINE_REQ_DIR_OUT, default_vals=[0])
        stack.callback(convert.release)
        inputs = {}
        for offset in busy_offsets:
            line = controller.get_line(offset)
            line.request(consumer=consumer, type=gpiod.LINE_REQ_DIR_IN)
            stack.callback(line.release)
            inputs[offset] = line

        def trigger(active):
            convert.set_value(int(active))

        def busy(offset):
            return bool(inputs[offset].get_value())

        yield trigger, busy
