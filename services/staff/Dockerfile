FROM alpine:3.21@sha256:bc21487101ae47172509130ee1092cc273a831968d64b617776d1f69c81e42ab

RUN apk add --no-cache \
        apache2~2.4 \
        php83-apache2~8.3 \
        php83-ctype~8.3 \
        php83-fileinfo~8.3 \
        php83-mbstring~8.3 \
        php83-pdo_pgsql~8.3 \
        php83-session~8.3 \
        sudo~1.9 \
    && addgroup -g 2001 ops \
    && adduser -D -H -u 2001 -G ops -s /sbin/nologin ops \
    && rm -f /etc/apache2/conf.d/*.conf \
    && mkdir -p /run/apache2 /srv/staff /tmp/sessions \
    && chown apache:apache /tmp/sessions && chmod 0700 /tmp/sessions \
    && ln -s /srv/staff/etc/northgate /etc/northgate \
    && ln -s /srv/staff/srv/ops /srv/ops

COPY conf/httpd.conf /etc/apache2/httpd.conf
COPY conf/php.ini /etc/php83/conf.d/90-staff.ini
COPY conf/sudoers /etc/sudoers.d/ops
COPY tools/ops-notice /usr/local/bin/ops-notice
COPY app /var/www/staff
RUN chmod 0440 /etc/sudoers.d/ops && chmod 0755 /usr/local/bin/ops-notice \
    && chown -R root:root /var/www/staff && chmod -R a+rX,go-w /var/www/staff

EXPOSE 80
CMD ["httpd", "-D", "FOREGROUND"]
