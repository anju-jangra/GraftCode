FROM python:3.13-bookworm

WORKDIR /usr/app

COPY ./booking-service/ /usr/app/booking-service/

RUN curl -fsSL https://grft.dev/get/gg | sh && dpkg -i gg.deb && rm gg.deb

RUN mkdir -p /usr/app/data

ENV BOOKING_DB_PATH=/usr/app/data/bookings.db

VOLUME ["/usr/app/data"]

EXPOSE 80 81

CMD ["gg", "--modules", "./booking-service/"]
