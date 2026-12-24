package com.ahmetkeles.orderservice;

import com.tngtech.archunit.core.domain.JavaClasses;
import com.tngtech.archunit.core.importer.ClassFileImporter;
import com.tngtech.archunit.core.importer.ImportOption;
import com.tngtech.archunit.library.freeze.FreezingArchRule;
import org.junit.jupiter.api.Test;
import org.springframework.boot.context.properties.ConfigurationProperties;
import org.springframework.kafka.core.KafkaTemplate;
import org.springframework.validation.annotation.Validated;

import java.time.Instant;

import static com.tngtech.archunit.lang.syntax.ArchRuleDefinition.classes;
import static com.tngtech.archunit.lang.syntax.ArchRuleDefinition.noClasses;
import static com.tngtech.archunit.library.Architectures.layeredArchitecture;
import static com.tngtech.archunit.library.GeneralCodingRules.NO_CLASSES_SHOULD_ACCESS_STANDARD_STREAMS;
import static com.tngtech.archunit.library.GeneralCodingRules.NO_CLASSES_SHOULD_USE_FIELD_INJECTION;

/**
 * Rules that fail the build, so nobody has to repeat them in review. Frozen rules
 * list today's exceptions in src/test/archunit-frozen; the list may only shrink.
 */
class GuardrailTest {

    private static final JavaClasses CLASSES = new ClassFileImporter()
            .withImportOption(new ImportOption.DoNotIncludeTests())
            .importPackages("com.ahmetkeles.orderservice");

    @Test
    void onlyTheOutboxTalksToKafka() {
        noClasses()
                .that().resideOutsideOfPackages("..orderservice.outbox..", "..orderservice.config..")
                .should().dependOnClassesThat().areAssignableTo(KafkaTemplate.class)
                .because("a direct send can be lost, or sent for a transaction that "
                        + "rolled back. Save an OutboxEvent in the same transaction instead")
                .check(CLASSES);
    }

    @Test
    void settingsAreCheckedAtStartup() {
        FreezingArchRule.freeze(classes()
                .that().areAnnotatedWith(ConfigurationProperties.class)
                .should().beAnnotatedWith(Validated.class)
                .because("a bad setting must stop the app at startup. Add @Validated "
                        + "and limits like @Positive, as RetentionProperties does"))
                .check(CLASSES);
    }

    @Test
    void newCodeDoesNotReadTheServerClock() {
        FreezingArchRule.freeze(noClasses()
                .should().callMethod(Instant.class, "now")
                .because("tests cannot control it. Inject java.time.Clock instead"))
                .check(CLASSES);
    }

    @Test
    void codeDoesNotSleep() {
        noClasses()
                .should().callMethod(Thread.class, "sleep", long.class)
                .because("a sleeping consumer blocks its whole partition. "
                        + "Use the Kafka retry policy or a scheduled job")
                .check(CLASSES);
    }

    @Test
    void codeUsesTheLoggerNotSystemOut() {
        NO_CLASSES_SHOULD_ACCESS_STANDARD_STREAMS.check(CLASSES);
    }

    @Test
    void dependenciesArriveThroughTheConstructor() {
        NO_CLASSES_SHOULD_USE_FIELD_INJECTION.check(CLASSES);
    }

    @Test
    void layersOnlyDependDownwards() {
        layeredArchitecture().consideringOnlyDependenciesInLayers()
                .layer("config").definedBy("..orderservice.config..")
                .layer("api").definedBy("..orderservice.api..")
                .layer("retention").definedBy("..orderservice.retention..")
                .layer("messaging").definedBy("..orderservice.messaging..")
                .layer("service").definedBy("..orderservice.service..")
                .layer("repository").definedBy("..orderservice.repository..")
                .layer("outbox").definedBy("..orderservice.outbox..")
                .layer("domain").definedBy("..orderservice.domain..")
                .whereLayer("config").mayNotBeAccessedByAnyLayer()
                .whereLayer("api").mayNotBeAccessedByAnyLayer()
                .whereLayer("retention").mayNotBeAccessedByAnyLayer()
                .whereLayer("messaging").mayOnlyBeAccessedByLayers("config", "retention")
                .whereLayer("service").mayOnlyBeAccessedByLayers("api", "messaging")
                .whereLayer("repository").mayOnlyBeAccessedByLayers("service")
                .whereLayer("outbox").mayOnlyBeAccessedByLayers("service", "retention")
                .because("message handling and the web must go through the business code, "
                        + "never straight to the database or the outbox")
                .check(CLASSES);
    }
}
