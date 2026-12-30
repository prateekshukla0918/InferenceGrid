# Worker runtime

Own the consumer loop, slot accounting, registration, lease renewals and drain behavior. Keep transport acknowledgement separate from committing an attempt outcome. A claimed stream entry alone grants no execution rights.
