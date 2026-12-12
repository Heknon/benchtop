import json
import os

import pika

TOTAL = 20_000
WINDOW = 1  # TODO: how many confirms may be outstanding at once?


class Publisher:
    def __init__(self) -> None:
        self.next_seq = 1
        self.retry: list[int] = []  # nacked sequence numbers to publish again
        self.outstanding: dict[int, int] = {}  # delivery tag -> sequence number
        self.tag = 0
        self.confirmed = 0
        self.nacked = 0
        params = pika.URLParameters(os.environ["AMQP_URL"])
        self.connection = pika.SelectConnection(params, on_open_callback=self.on_open,
                                             on_close_callback=lambda *_: self.connection.ioloop.stop())

    def on_open(self, connection) -> None:
        connection.channel(on_open_callback=self.on_channel)

    def on_channel(self, channel) -> None:
        self.channel = channel
        channel.confirm_delivery(self.on_confirm)
        channel.queue_declare("events", durable=True, callback=lambda _: self.fill())

    def fill(self) -> None:
        """Publish until WINDOW confirms are outstanding (or nothing is left)."""
        while len(self.outstanding) < WINDOW and (self.retry or self.next_seq <= TOTAL):
            if self.retry:
                seq = self.retry.pop()
            else:
                seq, self.next_seq = self.next_seq, self.next_seq + 1
            body = json.dumps({"seq": seq}).encode()
            self.channel.basic_publish("", "events", body, pika.BasicProperties(delivery_mode=2, message_id=str(seq)))
            self.tag += 1  # the broker numbers publishes on a confirm channel 1, 2, 3...
            self.outstanding[self.tag] = seq

    def on_confirm(self, frame) -> None:
        m = frame.method
        # TODO: with more than one outstanding, one ack or nack can cover many
        # publishes: when m.multiple is true it confirms every tag up to
        # m.delivery_tag. Handle both cases.
        tags = [m.delivery_tag]
        for t in tags:
            seq = self.outstanding.pop(t)
            if isinstance(m, pika.spec.Basic.Nack):
                self.nacked += 1
                self.retry.append(seq)  # the broker could not take it: publish it again
            else:
                self.confirmed += 1
        if self.confirmed >= TOTAL:
            self.connection.close()
        else:
            self.fill()


p = Publisher()
p.connection.ioloop.start()
print(f"confirmed {p.confirmed}, nacked and retried {p.nacked}")
