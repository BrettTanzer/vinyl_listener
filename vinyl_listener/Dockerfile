ARG BUILD_FROM=python:3.11-slim
FROM $BUILD_FROM

# Install ALSA, the required PulseAudio bridge plugins, and ffmpeg
RUN apt-get update && apt-get install -y \
    alsa-utils \
    libasound2-plugins \
    libpulse0 \
    ffmpeg \
    python3-pip \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /usr/src/app

# Install dependencies
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

# Copy the app logic
COPY run.py timestamp_logging.py shazam_offset.py catalog_selection.py catalog_match.py gap_detector.py mqtt_lifecycle.py shazam_lifecycle.py ./

# Run the script
CMD [ "python", "-u", "./run.py" ]
