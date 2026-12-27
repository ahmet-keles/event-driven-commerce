package com.ahmetkeles.orderservice.api;

import tools.jackson.core.JsonParser;
import tools.jackson.core.JsonToken;
import tools.jackson.databind.DeserializationContext;
import tools.jackson.databind.ValueDeserializer;

import java.math.BigDecimal;

class QuantityDeserializer extends ValueDeserializer<BigDecimal> {

    @Override
    public BigDecimal deserialize(JsonParser parser, DeserializationContext context) {
        int wholePart = context.readValue(parser, int.class);

        // WHY: Jackson reads 1e-9999999999 as the int 0 but refuses it as a BigDecimal.
        if (wholePart <= 0 || !parser.hasToken(JsonToken.VALUE_NUMBER_FLOAT)) {
            return BigDecimal.valueOf(wholePart);
        }

        return parser.getDecimalValue().stripTrailingZeros();
    }

    @Override
    public Object getNullValue(DeserializationContext context) {
        return context.findRootValueDeserializer(context.constructType(int.class))
                .getNullValue(context);
    }
}
