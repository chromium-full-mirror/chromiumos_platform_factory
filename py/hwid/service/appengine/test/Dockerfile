# Copyright 2018 The ChromiumOS Authors
# Use of this source code is governed by a BSD-style license that can be
# found in the LICENSE file.

FROM python:3.11

ARG workdir="/usr/src"
ARG gcloud_archive_name="google-cloud-sdk-426.0.0-linux-x86_64.tar.gz"

RUN cd "${workdir}" && \
  wget "https://dl.google.com/dl/cloudsdk/channels/rapid/downloads/${gcloud_archive_name}" && \
  tar xvf "${gcloud_archive_name}" && \
  apt update && apt install -y redis-server openjdk-21-jre && \
  google-cloud-sdk/install.sh \
    --rc-path /root/.bashrc \
    --additional-components app-engine-python app-engine-python-extras beta \
    --quiet && \
  rm "${gcloud_archive_name}"

# When preparing resources to build this docker image, `cros_hwid_service.sh`
# leverages hard-link to boost the process.  However, using hard-link has a
# side-effect that docker occasionally fails to detect file changes and uses
# its cached file contents when `ADD`-ing resources
# (ref: https://github.com/moby/moby/issues/42718).  To force docker to
# invalidate the cache when the resources have changed, `cros_hwid_service.sh`
# feeds the checksum of corresponding resources to the build-arg `src_version`
# and `requirements_version`, which make the following instruction looks
# differently whenever there are changes, and hence instructions afterward
# cannot leverage caches. (ref: https://docs.docker.com/build/cache/).

ARG requirements_version
RUN echo "${requirements_version}"
ADD requirements.txt "${workdir}/requirements.txt"

RUN pip install --require-hashes --no-deps \
      --target "${workdir}"/lib \
      --requirement "${workdir}"/requirements.txt

ARG src_version
RUN echo "${src_version}"

ADD start_server.sh "${workdir}/start_server.sh"
ADD check_datastore_status.sh "${workdir}/check_datastore_status.sh"
ADD . "${workdir}/hwid"

ENV PYTHONPATH="${workdir}/lib:${workdir}/hwid"
ENV CUSTOMIZE_SITE_DIR="${workdir}/lib"
ENV CLOUDSDK_CORE_PROJECT="chromeos-hwid-local-docker"
ENV DATASTORE_DATASET="chromeos-hwid-local-docker"
ENV DATASTORE_EMULATOR_HOST="localhost:8081"
ENV DATASTORE_EMULATOR_HOST_PATH="localhost:8081/datastore"
ENV DATASTORE_HOST="http://localhost:8081"
ENV DATASTORE_PROJECT_ID="chromeos-hwid-local-docker"
ENV DEPLOYMENT_TYPE="integration_test"
ENV START_SERVER_SCRIPT="${workdir}/start_server.sh"
ENV CROS_REGIONS_DATABASE="${workdir}/hwid/resource/cros-regions.json"


CMD ["/bin/sh", "-c", "exec bash \"${START_SERVER_SCRIPT}\" \"${DEPLOYMENT_TYPE}\""]
